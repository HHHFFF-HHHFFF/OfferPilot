"""OfferPilot 编排门面：将 LangGraph StateGraph 流式状态与 HITL 中断转换为标准 SSE 事件。"""

from __future__ import annotations

import os
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from langgraph.types import Command

from agent.graph import build_offerpilot_graph
from agent.tools.runtime import ToolRuntime
from mcp_hub.client_manager import MCPClientManager
from skills.engine import SkillsEngine
from storage.memory_repository import MemoryRepository
from storage.support_repository import SupportRepository
from utils.config_handler import agent_config


class OfferPilotOrchestrator:
    """对外提供流式执行（stream_run）与 HITL 审批恢复（resume_approval），并落盘全链路 Trace。"""

    def __init__(
        self,
        *,
        support_repository: SupportRepository | None = None,
        memory_repository: MemoryRepository | None = None,
        skills_engine: SkillsEngine | None = None,
        mcp_manager: MCPClientManager | None = None,
        tool_runtime: ToolRuntime | None = None,
        model: Any | None = None,
        use_llm: bool | None = None,
        checkpoint_db_path: str | Path | None = None,
        use_mcp_transport: bool = False,
    ):
        self.support_repository = support_repository or SupportRepository()
        self.memory_repository = memory_repository or MemoryRepository(
            self.support_repository.database_path
        )
        self.skills_engine = skills_engine or SkillsEngine()
        self.mcp_manager = mcp_manager or MCPClientManager(
            db_path=self.support_repository.database_path
        )
        self.tool_runtime = tool_runtime or ToolRuntime(
            support_repository=self.support_repository,
            memory_repository=self.memory_repository,
            skills_engine=self.skills_engine,
            mcp_manager=self.mcp_manager,
            use_mcp_transport=use_mcp_transport,
        )
        self._explicit_model = model
        self._use_llm = use_llm
        self.graph = build_offerpilot_graph(
            tool_runtime=self.tool_runtime,
            skills_engine=self.skills_engine,
            support_repository=self.support_repository,
            model_provider=self._resolve_model,
            checkpoint_db_path=checkpoint_db_path,
        )
        # 追踪挂起中的 run 所属用户与会话，防止跨用户恢复审批
        self._run_owners: dict[str, dict[str, Any]] = {}

    def close(self) -> None:
        conn = getattr(self.graph, "_checkpoint_conn", None)
        if conn is not None:
            conn.close()

    def _resolve_model(self):
        if self._explicit_model is not None:
            return self._explicit_model
        if self._use_llm is False:
            return None
        from model.factory import get_active_chat_client

        return get_active_chat_client()

    def stream_run(
        self,
        query: str,
        *,
        user_id: str,
        user_role: str = "member",
        conversation_id: str | None = None,
        conversation_history: list[dict[str, str]] | None = None,
        memory_context: str = "",
        images: list[str] | None = None,
    ) -> Iterator[dict[str, Any]]:
        run_id = uuid.uuid4().hex
        trace_id = uuid.uuid4().hex[:16]
        self._run_owners[run_id] = {
            "user_id": user_id,
            "conversation_id": conversation_id,
            "query": query,
            "started_at": time.perf_counter(),
        }
        initial_state = {
            "run_id": run_id,
            "trace_id": trace_id,
            "user_id": user_id,
            "user_role": user_role,
            "conversation_id": conversation_id,
            "query": query,
            "images": list(images or []),
            "conversation_history": conversation_history or [],
            "memory_context": memory_context,
            "artifacts": [],
            "tool_calls": [],
        }
        yield {
            "type": "run_meta",
            "run_id": run_id,
            "trace_id": trace_id,
            "content": "OfferPilot LangGraph 状态机已启动",
        }
        yield from self._consume_graph_stream(
            run_id=run_id,
            trace_id=trace_id,
            user_id=user_id,
            conversation_id=conversation_id,
            graph_input=initial_state,
            started_at=time.perf_counter(),
        )

    def resume_approval(
        self,
        run_id: str,
        *,
        user_id: str,
        decision: str,
        edited_content: str | None = None,
    ) -> Iterator[dict[str, Any]]:
        owner = self._run_owners.get(run_id)
        if owner is not None and owner["user_id"] != user_id:
            raise PermissionError("无权审批其他用户的挂起任务")

        # 若服务重启后内存中无缓存，通过 Checkpointer 状态验证归属
        config = {"configurable": {"thread_id": run_id}}
        snapshot = self.graph.get_state(config)
        if snapshot is None or not snapshot.values:
            raise KeyError("未找到对应的挂起运行记录或已过期")
        if snapshot.values.get("user_id") != user_id:
            raise PermissionError("无权审批其他用户的挂起任务")

        trace_id = snapshot.values.get("trace_id", uuid.uuid4().hex[:16])
        conversation_id = snapshot.values.get("conversation_id")
        yield {
            "type": "trace",
            "agent": "approval_gate_node",
            "content": f"收到人工审批指令（{decision}），正在从 SqliteSaver Checkpointer 恢复执行…",
        }
        yield from self._consume_graph_stream(
            run_id=run_id,
            trace_id=trace_id,
            user_id=user_id,
            conversation_id=conversation_id,
            graph_input=Command(
                resume={"decision": decision, "edited_content": edited_content}
            ),
            started_at=time.perf_counter(),
        )

    def _consume_graph_stream(
        self,
        *,
        run_id: str,
        trace_id: str,
        user_id: str,
        conversation_id: str | None,
        graph_input: Any,
        started_at: float,
    ) -> Iterator[dict[str, Any]]:
        config = {
            "configurable": {"thread_id": run_id},
            "recursion_limit": int(agent_config.get("recursion_limit", 20)),
        }
        existing_snapshot = self.graph.get_state(config)
        route_mode = (
            existing_snapshot.values.get("route_mode", "fast_path")
            if existing_snapshot and existing_snapshot.values
            else "fast_path"
        )
        active_skill_id: str | None = (
            existing_snapshot.values.get("active_skill_id")
            if existing_snapshot and existing_snapshot.values
            else None
        )
        collected_tools: list[dict[str, Any]] = []
        step_count = 0
        thinking_round = 0
        interrupted_payload: dict[str, Any] | None = None
        final_answer = ""
        streamed_parts: list[str] = []
        streamed_started = False

        def emit_thought(stage: str, summary: str) -> dict[str, Any]:
            nonlocal thinking_round
            thinking_round += 1
            return {
                "type": "thinking_step",
                "run_id": run_id,
                "round": thinking_round,
                "elapsed_ms": int((time.perf_counter() - started_at) * 1000),
                "stage": stage,
                "content": summary,
            }

        for stream_mode, payload in self.graph.stream(
            graph_input, config=config, stream_mode=["updates", "custom"]
        ):
            if stream_mode == "custom":
                if not isinstance(payload, dict):
                    continue
                evt_type = payload.get("type")
                if evt_type == "answer_reset":
                    streamed_parts.clear()
                    streamed_started = False
                    yield {"type": "answer_reset", "content": ""}
                elif evt_type == "answer_delta" and payload.get("content"):
                    if not streamed_started:
                        streamed_started = True
                        yield {
                            "type": "answer_start",
                            "agent": payload.get("agent") or active_skill_id or "offerpilot",
                            "content": "",
                        }
                    token = str(payload["content"])
                    streamed_parts.append(token)
                    yield {
                        "type": "answer_delta",
                        "agent": payload.get("agent") or active_skill_id or "offerpilot",
                        "content": token,
                    }
                continue

            update = payload
            if "__interrupt__" in update:
                interrupt_items = update["__interrupt__"]
                if interrupt_items:
                    first = interrupt_items[0]
                    interrupted_payload = getattr(first, "value", first)
                continue

            for node_name, node_output in update.items():
                if not isinstance(node_output, dict):
                    continue
                step_count += 1
                if node_output.get("route_mode"):
                    route_mode = node_output["route_mode"]
                if node_output.get("active_skill_id"):
                    active_skill_id = node_output["active_skill_id"]

                if node_name == "router_planner_node":
                    yield emit_thought(
                        "plan",
                        "[Planner] 已识别任务意图，安排按需技能与多源并发取证路径。"
                        if route_mode == "plan_execute"
                        else "[Planner] 属于轻量查询或追问，走 Fast-Path 快速直出。",
                    )
                    yield {
                        "type": "trace",
                        "agent": "router_planner_node",
                        "content": f"[{route_mode}] {node_output.get('route_reason', '')}",
                    }
                    if node_output.get("plan"):
                        yield {
                            "type": "plan_update",
                            "run_id": run_id,
                            "route_mode": route_mode,
                            "steps": node_output["plan"],
                        }
                elif node_name == "skill_loader_node":
                    yield emit_thought(
                        "skill",
                        f"[Skill · Workers] 已加载「{node_output.get('active_skill_name')}」，正通过 Send 并行拉取简历、知识库与项目上下文。",
                    )
                    yield {
                        "type": "skill_activated",
                        "run_id": run_id,
                        "skill_id": node_output.get("active_skill_id"),
                        "skill_name": node_output.get("active_skill_name"),
                        "allowed_tools": node_output.get("allowed_tools", []),
                    }
                    yield {
                        "type": "trace",
                        "agent": "skill_loader_node",
                        "skill_id": node_output.get("active_skill_id"),
                        "content": (
                            f"已按需加载技能「{node_output.get('active_skill_name')}」，"
                            f"开放 {len(node_output.get('allowed_tools', []))} 项必要工具。"
                        ),
                    }
                elif node_name in {"parallel_tool_worker", "fast_executor_node", "commit_action_node"}:
                    if node_name == "fast_executor_node":
                        yield emit_thought("execute", "[Fast-Executor] 已结合多轮上下文与检索资料生成回答。")
                    elif node_name == "commit_action_node":
                        yield emit_thought("commit", "[HITL Commit] 人工审批通过，已将新版简历安全写入工作区。")
                    for tool_rec in node_output.get("tool_calls", []):
                        collected_tools.append(tool_rec)
                        yield {
                            "type": "tool_event",
                            "run_id": run_id,
                            "tool_name": tool_rec["tool_name"],
                            "source": tool_rec["source"],
                            "status": tool_rec["status"],
                            "duration_ms": tool_rec["duration_ms"],
                            "security_flagged": tool_rec["security_flagged"],
                            "summary": tool_rec["summary"],
                        }
                        yield {
                            "type": "trace",
                            "agent": node_name,
                            "content": (
                                f"工具 `{tool_rec['tool_name']}` ({tool_rec['source']}) "
                                f"执行 {tool_rec['status']}（{tool_rec['duration_ms']}ms）"
                            ),
                        }
                elif node_name == "critic_refiner_node":
                    is_write_skill = active_skill_id == "code_grounded_resume"
                    yield emit_thought(
                        "refine",
                        "[Critic → Refiner] 已完成前置挑刺评审并生成简历改写方案与 Diff。"
                        if is_write_skill
                        else "[Refiner] 已整合多源真实资料与项目记忆，完成流式分析输出。",
                    )
                    yield {
                        "type": "trace",
                        "agent": "critic_refiner_subgraph",
                        "content": "已完成方案评审与内容整理。",
                    }
                    if node_output.get("plan"):
                        yield {
                            "type": "plan_update",
                            "run_id": run_id,
                            "route_mode": route_mode,
                            "steps": node_output["plan"],
                        }
                elif node_name == "verifier_node":
                    passed = node_output.get("verification_passed", True)
                    v_mode = node_output.get("verification_mode", "rule_only")
                    mode_label = (
                        "模型+规则" if v_mode == "llm_and_rule" else ("仅确定性规则" if v_mode == "rule_only" else "未通过")
                    )
                    yield emit_thought(
                        "verify",
                        f"[Verifier] 证据核验通过（{mode_label}），未发现夸大或编造指标。"
                        if passed
                        else "[Verifier] 检出缺少资料依据的表述，触发自动复查修正。",
                    )
                    yield {
                        "type": "trace",
                        "agent": "verifier_node",
                        "content": (
                            f"内容核验{'通过' if passed else '未通过，触发自动修正'}（{mode_label}）："
                            f"{node_output.get('verification_feedback', '')}"
                        ),
                    }
                elif node_name == "post_memory_node":
                    if node_output.get("plan"):
                        yield {
                            "type": "plan_update",
                            "run_id": run_id,
                            "route_mode": route_mode,
                            "steps": node_output["plan"],
                        }
                    if node_output.get("final_answer"):
                        final_answer = node_output["final_answer"]

                if node_output.get("final_answer") and not final_answer:
                    final_answer = node_output["final_answer"]

        latency_ms = int((time.perf_counter() - started_at) * 1000)

        streamed_text = "".join(streamed_parts).strip()

        if interrupted_payload is not None:
            snapshot = self.graph.get_state(config)
            draft_preview = snapshot.values.get("draft_output", "") if snapshot and snapshot.values else ""
            if draft_preview and not streamed_started:
                yield {"type": "answer_start", "agent": "offerpilot", "content": ""}
                for chunk in _chunk_text(draft_preview):
                    yield {"type": "answer_delta", "agent": "offerpilot", "content": chunk}
            yield {
                "type": "approval_required",
                "run_id": run_id,
                "trace_id": trace_id,
                "approval": interrupted_payload,
                "content": f"等待人工审批：{interrupted_payload.get('title', '写操作确认')}",
            }
            self.support_repository.save_run_trace(
                run_id=run_id,
                trace_id=trace_id,
                user_id=user_id,
                conversation_id=conversation_id,
                route_mode=route_mode,
                active_skill_id=active_skill_id,
                step_count=step_count,
                tool_calls=collected_tools,
                latency_ms=latency_ms,
                status="waiting_approval",
            )
            return

        if streamed_started:
            # 若后置节点（如 Fail-Closed 拦截说明或落盘回执）追加了后缀，仅补发增量后缀
            if final_answer and final_answer.startswith(streamed_text) and len(final_answer) > len(streamed_text):
                suffix = final_answer[len(streamed_text):]
                for chunk in _chunk_text(suffix):
                    yield {
                        "type": "answer_delta",
                        "agent": active_skill_id or "offerpilot",
                        "content": chunk,
                    }
        else:
            yield {"type": "answer_start", "agent": active_skill_id or "offerpilot", "content": ""}
            for chunk in _chunk_text(final_answer):
                yield {
                    "type": "answer_delta",
                    "agent": active_skill_id or "offerpilot",
                    "content": chunk,
                }
        yield {
            "type": "answer_end",
            "run_id": run_id,
            "trace_id": trace_id,
            "skill_id": active_skill_id,
            "route_mode": route_mode,
            "latency_ms": latency_ms,
            "content": "",
        }
        final_snapshot = self.graph.get_state(config)
        all_tool_calls = (
            list(final_snapshot.values.get("tool_calls", []))
            if final_snapshot and final_snapshot.values
            else collected_tools
        )
        if final_snapshot and final_snapshot.values:
            route_mode = final_snapshot.values.get("route_mode", route_mode)
            active_skill_id = final_snapshot.values.get("active_skill_id", active_skill_id)
        self.support_repository.save_run_trace(
            run_id=run_id,
            trace_id=trace_id,
            user_id=user_id,
            conversation_id=conversation_id,
            route_mode=route_mode,
            active_skill_id=active_skill_id,
            step_count=step_count,
            tool_calls=all_tool_calls,
            latency_ms=latency_ms,
            status="completed",
        )


def _chunk_text(text: str, size: int = 36) -> Iterator[str]:
    for idx in range(0, len(text), size):
        yield text[idx : idx + size]
