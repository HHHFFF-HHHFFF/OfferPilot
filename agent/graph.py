"""OfferPilot 核心 LangGraph StateGraph 编排图定义。

核心原语：
- 显式 StateGraph + Reducer（add_messages / operator.add）
- Fast-Path vs Plan-and-Execute 条件边路由
- Send API 动态并发扇出多路 MCP / 本地工具
- 独立 Critic-Refiner Subgraph 上下文隔离
- Verifier 证据锚定核验与有上限回流熔断
- 原生 interrupt() + SqliteSaver Checkpointer 实现可恢复 HITL 人工审批
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send, interrupt

from agent.state import (
    OfferPilotState,
    PlanStep,
    PlannerDecision,
    ToolArtifact,
    ToolCallRecord,
    ToolDispatchItem,
    VerifierDecision,
)
from agent.subgraphs.critic_refiner import build_critic_refiner_subgraph
from agent.tools.runtime import ToolRuntime
from skills.engine import SkillsEngine
from storage.support_repository import SupportRepository
from utils.config_handler import agent_config
from utils.logger_handler import logger
from utils.path_tool import get_abs_path
from utils.prompt_loader import (
    load_executor_prompts,
    load_planner_prompts,
    load_verifier_prompts,
)

URL_PATTERN = re.compile(r"https?://[^\s\])>\"']+")


def _fallback_plan(query: str) -> PlannerDecision:
    normalized = query.lower()
    if any(kw in normalized for kw in ("改简历", "改写简历", "重写简历", "简历优化", "保存简历", "diff", "代码级", "star")):
        return PlannerDecision(
            route_mode="plan_execute",
            skill_id="code_grounded_resume",
            reason="检测到简历改写与源码核验需求，进入 Plan-Execute + HITL 审批编排。",
            steps=[
                "激活代码级简历改写 Skill 并锁定最小工具集",
                "并行读取主简历、项目架构与知识库笔记",
                "Critic-Refiner 隔离评审并生成量化 Diff",
                "Verifier 证据核验与人工审批落盘",
            ],
        )
    if any(kw in normalized for kw in ("复盘", "一面", "二面", "没答好", "答崩", "卡壳", "失分", "薄弱点总结")):
        return PlannerDecision(
            route_mode="plan_execute",
            skill_id="interview_postmortem",
            reason="检测到面试复盘需求，进入多源知识检索与薄弱点记忆沉淀编排。",
            steps=[
                "激活面试复盘 Skill 与归因评分量表",
                "并行检索知识库参考资料与历史薄弱点",
                "结构化归因与高分答案重构",
                "Verifier 核验并自动沉淀遗忘曲线记忆",
            ],
        )
    if any(kw in normalized for kw in ("jd", "岗位", "招聘", "gap", "匹配度", "备战", "分析这个职位")) or URL_PATTERN.search(query):
        return PlannerDecision(
            route_mode="plan_execute",
            skill_id="jd_gap_analysis",
            reason="检测到目标岗位 JD 分析需求，进入多源并行 Fan-out 匹配评估编排。",
            steps=[
                "激活 JD 深度解码 Skill（L2 按需加载）",
                "通过 Send API 并行拉取 JD、本地简历、知识库与薄弱点",
                "Critic-Refiner 独立子图生成岗位匹配矩阵",
                "Verifier 核验引用依据并输出备考行动清单",
            ],
        )
    return PlannerDecision(
        route_mode="fast_path",
        skill_id=None,
        reason="属于轻量单点问答或状态查询，走 Fast-Path 降低延迟。",
        steps=["单步动态工具调用与直接回答"],
    )


def _build_parallel_dispatch(query: str, skill_id: str | None) -> list[ToolDispatchItem]:
    items: list[ToolDispatchItem] = []
    url_match = URL_PATTERN.search(query)
    if skill_id == "jd_gap_analysis":
        if url_match:
            items.append(
                {
                    "step_id": "fetch_jd",
                    "tool_name": "web__fetch_webpage",
                    "arguments": {"url": url_match.group(0)},
                }
            )
        items.extend(
            [
                {
                    "step_id": "read_resume",
                    "tool_name": "fs__read_workspace_file",
                    "arguments": {"relative_path": "resume_master.md"},
                },
                {
                    "step_id": "search_kb",
                    "tool_name": "career__search_knowledge",
                    "arguments": {"query": query[:240], "top_k": 6},
                },
                {
                    "step_id": "recall_weaknesses",
                    "tool_name": "career__recall_weakness_memories",
                    "arguments": {"topic": "", "limit": 6},
                },
                {
                    "step_id": "read_rubric",
                    "tool_name": "skill__read_reference",
                    "arguments": {
                        "skill_id": "jd_gap_analysis",
                        "reference_path": "references/ai_engineer_rubric.md",
                    },
                },
            ]
        )
    elif skill_id == "code_grounded_resume":
        items.extend(
            [
                {
                    "step_id": "read_resume",
                    "tool_name": "fs__read_workspace_file",
                    "arguments": {"relative_path": "resume_master.md"},
                },
                {
                    "step_id": "inspect_code",
                    "tool_name": "fs__list_workspace_files",
                    "arguments": {"subdir": "project:"},
                },
                {
                    "step_id": "search_kb",
                    "tool_name": "career__search_knowledge",
                    "arguments": {"query": query[:240], "top_k": 6},
                },
                {
                    "step_id": "read_checklist",
                    "tool_name": "skill__read_reference",
                    "arguments": {
                        "skill_id": "code_grounded_resume",
                        "reference_path": "references/star_checklist.md",
                    },
                },
            ]
        )
    elif skill_id == "interview_postmortem":
        items.extend(
            [
                {
                    "step_id": "search_kb",
                    "tool_name": "career__search_knowledge",
                    "arguments": {"query": query[:240], "top_k": 6},
                },
                {
                    "step_id": "recall_weaknesses",
                    "tool_name": "career__recall_weakness_memories",
                    "arguments": {"topic": "", "limit": 8},
                },
                {
                    "step_id": "read_postmortem_schema",
                    "tool_name": "skill__read_reference",
                    "arguments": {
                        "skill_id": "interview_postmortem",
                        "reference_path": "references/postmortem_schema.md",
                    },
                },
            ]
        )
    return items


def _format_history_as_messages(
    history: list[dict[str, str]] | None,
    *,
    max_messages: int = 6,
    max_chars_per_msg: int = 3000,
) -> list[dict[str, str]]:
    """将最近多轮对话整理为标准 user/assistant 消息列表，注入模型上下文。"""
    if not history:
        return []
    recent = history[-max_messages:]
    formatted: list[dict[str, str]] = []
    for item in recent:
        role = item.get("role")
        content = str(item.get("content") or "").strip()
        if role not in {"user", "assistant"} or not content:
            continue
        if len(content) > max_chars_per_msg:
            content = content[:max_chars_per_msg] + "\n…（已截断过长历史）"
        formatted.append({"role": role, "content": content})
    return formatted


def _format_history_as_text(
    history: list[dict[str, str]] | None,
    *,
    max_messages: int = 6,
    max_chars_per_msg: int = 1800,
) -> str:
    """将最近多轮对话整理为可读文本块，供 Planner 与 Critic-Refiner 子图引用。"""
    msgs = _format_history_as_messages(
        history, max_messages=max_messages, max_chars_per_msg=max_chars_per_msg
    )
    if not msgs:
        return ""
    lines = []
    for msg in msgs:
        speaker = "用户" if msg["role"] == "user" else "助手"
        lines.append(f"[{speaker}] {msg['content']}")
    return "\n\n".join(lines)


def _parse_json_object(text: str) -> dict[str, Any]:
    matched = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if matched is None:
        raise ValueError("未找到 JSON 对象")
    return json.loads(matched.group(0))


def _check_unverified_numeric_claims(draft: str, artifacts: list[ToolArtifact]) -> list[str]:
    """轻量确定性防穿帮检查：拦截草稿中明显夸大且未在证据中出现的 QPS/百倍提升等数字宣称。"""
    corpus = "\n".join(item["summary"] for item in artifacts)
    suspicious_patterns = re.findall(r"(?:提升|降低|优化|高达|达到)\s*(\d+(?:\.\d+)?\s*(?:%|倍|QPS|qps))", draft)
    unsupported = [metric for metric in suspicious_patterns if metric.replace(" ", "") not in corpus.replace(" ", "")]
    return unsupported


def build_offerpilot_graph(
    *,
    tool_runtime: ToolRuntime,
    skills_engine: SkillsEngine,
    support_repository: SupportRepository,
    model_provider,
    checkpoint_db_path: str | Path | None = None,
):
    """构建并编译完整的 OfferPilot LangGraph StateGraph（含 SqliteSaver Checkpointer）。"""
    critic_refiner_subgraph = build_critic_refiner_subgraph(model_provider)

    def router_planner_node(state: OfferPilotState) -> dict[str, Any]:
        query = state["query"]
        l1_catalog = skills_engine.render_l1_catalog()
        history_text = _format_history_as_text(
            state.get("conversation_history"), max_messages=4, max_chars_per_msg=600
        )
        planner_user_content = (
            f"最近会话上下文：\n{history_text}\n\n当前用户新消息：{query}"
            if history_text
            else query
        )
        decision: PlannerDecision | None = None
        model = model_provider()
        if model is not None:
            try:
                response = model.invoke(
                    [
                        {
                            "role": "system",
                            "content": (
                                f"{load_planner_prompts()}\n\n{l1_catalog}\n\n"
                                '输出 JSON：{"route_mode":"fast_path|plan_execute","skill_id":null|"...",'
                                '"reason":"...","steps":["..."]}'
                            ),
                        },
                        {"role": "user", "content": planner_user_content},
                    ]
                )
                raw = getattr(response, "content", str(response))
                parsed = PlannerDecision.model_validate(_parse_json_object(raw))
                if parsed.skill_id and skills_engine.get_metadata(parsed.skill_id) is None:
                    parsed = _fallback_plan(query)
                decision = parsed
            except Exception as error:
                logger.warning("[Planner] 模型规划失败，降级到本地路由：%s", error)

        if decision is None:
            decision = _fallback_plan(query)

        plan_steps: list[PlanStep] = [
            {
                "step_id": f"step_{idx + 1}",
                "title": title,
                "tool_or_action": decision.skill_id or "fast_path",
                "depends_on": [f"step_{idx}"] if idx > 0 else [],
                "status": "pending",
            }
            for idx, title in enumerate(decision.steps or ["执行任务并整合回答"])
        ]
        if plan_steps:
            plan_steps[0]["status"] = "done"

        return {
            "route_mode": decision.route_mode,
            "route_reason": decision.reason,
            "active_skill_id": decision.skill_id,
            "plan": plan_steps,
            "retry_count": 0,
            "max_retries": int(agent_config.get("max_retries", 2)),
        }

    def fast_executor_node(state: OfferPilotState) -> dict[str, Any]:
        query = state["query"]
        user_id = state["user_id"]
        user_role = state.get("user_role", "member")
        allowed_fast_tools = [
            "career__search_knowledge",
            "career__recall_weakness_memories",
            "career__list_applications",
            "fs__list_workspace_files",
        ]
        tool_calls_out: list[ToolCallRecord] = []
        artifacts_out: list[ToolArtifact] = []

        # 按关键词优先执行一次轻量只读工具，确保离线和在线均可给出真实数据
        if any(kw in query for kw in ("投递", "看板", "申请", "进度", "公司")):
            tool_name, args = "career__list_applications", {}
        elif any(kw in query for kw in ("薄弱", "盲区", "复习", "错题", "记忆")):
            tool_name, args = "career__recall_weakness_memories", {"topic": "", "limit": 6}
        elif any(kw in query for kw in ("简历文件", "工作区", "有哪些文件")):
            tool_name, args = "fs__list_workspace_files", {"subdir": ""}
        else:
            tool_name, args = "career__search_knowledge", {"query": query[:160], "top_k": 3}

        exec_result = tool_runtime.execute(
            tool_name,
            args,
            user_id=user_id,
            user_role=user_role,
            allowed_tools=allowed_fast_tools,
            allow_write=False,
        )
        tool_calls_out.append(
            {
                "tool_name": exec_result.tool_name,
                "source": exec_result.source,
                "arguments": exec_result.arguments,
                "status": exec_result.status,
                "duration_ms": exec_result.duration_ms,
                "summary": exec_result.output[:180],
                "security_flagged": exec_result.security_flagged,
            }
        )
        artifacts_out.append(
            {
                "step_id": "fast_tool",
                "tool_name": exec_result.tool_name,
                "source": exec_result.source,
                "summary": exec_result.output,
                "raw_chars": exec_result.raw_chars,
                "untrusted": exec_result.untrusted,
                "security_flagged": exec_result.security_flagged,
                "status": exec_result.status,
            }
        )

        answer = ""
        model = model_provider()
        if model is not None:
            try:
                bound_tools = tool_runtime.to_langchain_tools(
                    user_id=user_id,
                    user_role=user_role,
                    allowed_tools=allowed_fast_tools,
                    include_write=False,
                )
                runnable = model.bind_tools(bound_tools) if hasattr(model, "bind_tools") else model
                history_messages = _format_history_as_messages(
                    state.get("conversation_history"), max_messages=6, max_chars_per_msg=3200
                )
                messages: list[dict[str, Any]] = [
                    {"role": "system", "content": load_executor_prompts()},
                    *history_messages,
                    {
                        "role": "user",
                        "content": (
                            f"补充长期记忆（仅作参考）：{state.get('memory_context') or '无'}\n"
                            f"本轮工具 [{exec_result.tool_name}] 检索结果：\n{exec_result.output}\n\n"
                            f"请结合上方完整的多轮对话上下文与本轮检索资料，直接回答当前问题：{query}"
                        ),
                    },
                ]
                images = state.get("images") or []
                writer = None
                try:
                    writer = get_stream_writer()
                except Exception:
                    writer = None

                if hasattr(model, "stream_invoke") and writer is not None:
                    parts: list[str] = []
                    for token in model.stream_invoke(messages, images=images if images else None):
                        parts.append(token)
                        writer({"type": "answer_delta", "agent": "offerpilot", "content": token})
                    answer = "".join(parts).strip()
                else:
                    response = (
                        runnable.invoke(messages, images=images)
                        if images and hasattr(runnable, "enable_vision")
                        else runnable.invoke(messages)
                    )
                    answer = getattr(response, "content", str(response)).strip()
            except Exception as error:
                logger.warning("[FastExecutor] 模型调用失败，使用工具结果摘要降级：%s", error)

        if not answer:
            answer = (
                f"已通过 Fast-Path 调用 `{exec_result.tool_name}` 检索结果：\n\n"
                f"```json\n{exec_result.output[:1200]}\n```"
            )

        updated_plan = [dict(step, status="done") for step in state.get("plan", [])]
        return {
            "allowed_tools": allowed_fast_tools,
            "artifacts": artifacts_out,
            "tool_calls": tool_calls_out,
            "final_answer": answer,
            "plan": updated_plan,
            "messages": [HumanMessage(content=query), AIMessage(content=answer)],
        }

    def skill_loader_node(state: OfferPilotState) -> dict[str, Any]:
        skill_id = state.get("active_skill_id") or "jd_gap_analysis"
        loaded = skills_engine.load_skill(skill_id)
        dispatch_queue = _build_parallel_dispatch(state["query"], skill_id)
        updated_plan = list(state.get("plan", []))
        if len(updated_plan) > 1:
            updated_plan[1] = dict(updated_plan[1], status="running")
        return {
            "active_skill_id": loaded.metadata.skill_id,
            "active_skill_name": loaded.metadata.name,
            "active_skill_instruction": loaded.instruction,
            "allowed_tools": list(loaded.metadata.allowed_tools),
            "tool_dispatch_queue": dispatch_queue,
            "plan": updated_plan,
        }

    def fan_out_tools(state: OfferPilotState) -> list[Send] | str:
        queue = state.get("tool_dispatch_queue") or []
        if not queue:
            return "critic_refiner_node"
        return [
            Send(
                "parallel_tool_worker",
                {
                    "step_id": item["step_id"],
                    "tool_name": item["tool_name"],
                    "arguments": item["arguments"],
                    "user_id": state["user_id"],
                    "user_role": state.get("user_role", "member"),
                    "allowed_tools": state.get("allowed_tools", []),
                },
            )
            for item in queue
        ]

    def parallel_tool_worker(worker_input: dict[str, Any]) -> dict[str, Any]:
        result = tool_runtime.execute(
            worker_input["tool_name"],
            worker_input.get("arguments", {}),
            user_id=worker_input["user_id"],
            user_role=worker_input.get("user_role", "member"),
            allowed_tools=worker_input.get("allowed_tools"),
            allow_write=False,
        )
        artifact: ToolArtifact = {
            "step_id": worker_input["step_id"],
            "tool_name": result.tool_name,
            "source": result.source,
            "summary": result.output,
            "raw_chars": result.raw_chars,
            "untrusted": result.untrusted,
            "security_flagged": result.security_flagged,
            "status": result.status,
        }
        record: ToolCallRecord = {
            "tool_name": result.tool_name,
            "source": result.source,
            "arguments": result.arguments,
            "status": result.status,
            "duration_ms": result.duration_ms,
            "summary": result.output[:180],
            "security_flagged": result.security_flagged,
        }
        return {"artifacts": [artifact], "tool_calls": [record]}

    def critic_refiner_node(state: OfferPilotState) -> dict[str, Any]:
        sub_input = {
            "query": state["query"],
            "images": state.get("images", []),
            "skill_id": state.get("active_skill_id") or "",
            "skill_instruction": state.get("active_skill_instruction") or "",
            "artifacts": state.get("artifacts", []),
            "memory_context": state.get("memory_context", ""),
            "conversation_history": state.get("conversation_history", []),
            "verification_feedback": state.get("verification_feedback", ""),
        }
        parent_writer = None
        try:
            parent_writer = get_stream_writer()
        except Exception:
            parent_writer = None

        subgraph_result: dict[str, Any] = {}
        if parent_writer is not None:
            for mode, chunk in critic_refiner_subgraph.stream(
                sub_input, stream_mode=["values", "custom"]
            ):
                if mode == "custom":
                    parent_writer(chunk)
                elif isinstance(chunk, dict):
                    subgraph_result = chunk
        else:
            subgraph_result = critic_refiner_subgraph.invoke(sub_input)

        updated_plan = list(state.get("plan", []))
        for idx, step in enumerate(updated_plan):
            if idx <= 2:
                updated_plan[idx] = dict(step, status="done")
        return {
            "critic_notes": subgraph_result.get("critic_notes", ""),
            "draft_output": subgraph_result.get("draft_output", ""),
            "pending_approval": subgraph_result.get("pending_approval"),
            "plan": updated_plan,
        }

    def verifier_node(state: OfferPilotState) -> dict[str, Any]:
        draft = state.get("draft_output", "")
        pending = state.get("pending_approval")
        artifacts = state.get("artifacts", [])
        retry_count = int(state.get("retry_count", 0))

        # 若存在待落盘简历，直接对最终待写入正文做核验，防止“解释文本过审、落盘正文夹带未证实指标”
        verify_target = pending["content"] if pending and pending.get("content") else draft
        unsupported = _check_unverified_numeric_claims(verify_target, artifacts)
        if pending and draft:
            draft_unsupported = _check_unverified_numeric_claims(draft, artifacts)
            for claim in draft_unsupported:
                if claim not in unsupported:
                    unsupported.append(claim)

        decision: VerifierDecision | None = None
        verification_mode = "rule_only"
        # 分级治理：仅当存在待写盘简历（高风险写操作）时启用 LLM + 规则双核验；
        # 纯只读分析走零延迟确定性防造假规则，避免额外阻塞拖慢流式体验。
        model = model_provider() if (pending and pending.get("content")) else None
        if model is not None:
            try:
                evidence_preview = "\n".join(
                    f"[{item['tool_name']}] {item['summary'][:500]}" for item in artifacts
                )
                response = model.invoke(
                    [
                        {"role": "system", "content": load_verifier_prompts()},
                        {
                            "role": "user",
                            "content": f"待核验内容：\n{verify_target}\n\n工具证据：\n{evidence_preview}",
                        },
                    ]
                )
                raw = getattr(response, "content", str(response))
                decision = VerifierDecision.model_validate(_parse_json_object(raw))
                verification_mode = "llm_and_rule"
            except Exception as error:
                logger.warning("[Verifier] 模型核验失败，降级为确定性证据规则：%s", error)

        if decision is None:
            passed = len(unsupported) == 0
            decision = VerifierDecision(
                passed=passed,
                feedback=(
                    "已通过确定性证据规则检查（未配置模型核验或模型不可用）。"
                    if passed
                    else f"检测到未在工具证据中出现的量化宣称：{', '.join(unsupported)}，请改写为有据可查的事实描述。"
                ),
                unsupported_claims=unsupported,
            )
        elif unsupported:
            decision = VerifierDecision(
                passed=False,
                feedback=f"{decision.feedback} 确定性规则额外检出无依据指标：{', '.join(unsupported)}",
                unsupported_claims=list({*decision.unsupported_claims, *unsupported}),
            )

        if not decision.passed:
            verification_mode = "failed"

        updated_pending = pending
        if pending and pending.get("content"):
            content_hash = hashlib.sha256(pending["content"].encode("utf-8")).hexdigest()[:16]
            updated_pending = {
                **pending,
                "content_hash": content_hash,
                "verification_mode": verification_mode,
                "verification_feedback": decision.feedback,
            }

        return {
            "verification_passed": decision.passed,
            "verification_mode": verification_mode,
            "verification_feedback": decision.feedback,
            "unsupported_claims": decision.unsupported_claims,
            "retry_count": retry_count + (0 if decision.passed else 1),
            "pending_approval": updated_pending,
            "final_answer": draft,
        }

    def route_after_verifier(state: OfferPilotState) -> str:
        if not state.get("verification_passed", True):
            if int(state.get("retry_count", 0)) <= int(state.get("max_retries", 2)):
                return "critic_refiner_node"
            # Fail-Closed：重试耗尽仍未通过核验时，禁止进入写盘审批门
            return "post_memory_node"
        if state.get("pending_approval") and state.get("user_role") == "admin":
            return "approval_gate_node"
        return "post_memory_node"

    def approval_gate_node(state: OfferPilotState) -> dict[str, Any]:
        """调用 LangGraph 原生 interrupt() 挂起图执行，等待人工审查 Diff 后通过 Command(resume=...) 恢复。"""
        pending = state.get("pending_approval")
        resume_payload = interrupt(pending)
        decision = "rejected"
        edited_content: str | None = None
        if isinstance(resume_payload, dict):
            decision = str(resume_payload.get("decision", "rejected"))
            if resume_payload.get("edited_content"):
                edited_content = str(resume_payload["edited_content"])
        elif isinstance(resume_payload, str):
            decision = resume_payload
        return {
            "approval_decision": "approved" if decision in {"approved", "edited"} else "rejected",
            "approval_edited_content": edited_content,
        }

    def route_after_approval(state: OfferPilotState) -> str:
        if state.get("approval_decision") in {"approved", "edited"}:
            return "commit_action_node"
        return "post_memory_node"

    def commit_action_node(state: OfferPilotState) -> dict[str, Any]:
        pending = state.get("pending_approval")
        if not pending:
            return {"commit_result": "无待提交写操作。"}
        target_path = pending["target_path"]
        edited_content = state.get("approval_edited_content")
        final_content = edited_content or pending["content"]

        # Fail-Closed 落盘前完整性校验：原稿需哈希匹配且已过审；人工二次编辑需重新过规则核验
        if not state.get("verification_passed", False):
            blocked_msg = "写入被拦截：当前草稿未通过 Verifier 核验。"
            return {
                "commit_result": blocked_msg,
                "final_answer": (state.get("final_answer") or state.get("draft_output", ""))
                + f"\n\n---\n🛡️ **{blocked_msg}**",
            }
        if edited_content:
            edited_unsupported = _check_unverified_numeric_claims(
                edited_content, state.get("artifacts", [])
            )
            if edited_unsupported:
                blocked_msg = (
                    f"写入被拦截：人工编辑内容包含未在证据中出现的量化宣称（{', '.join(edited_unsupported)}）。"
                )
                return {
                    "commit_result": blocked_msg,
                    "final_answer": (state.get("final_answer") or state.get("draft_output", ""))
                    + f"\n\n---\n🛡️ **{blocked_msg}**",
                }
        else:
            expected_hash = pending.get("content_hash", "")
            actual_hash = hashlib.sha256(final_content.encode("utf-8")).hexdigest()[:16]
            if expected_hash and actual_hash != expected_hash:
                blocked_msg = "写入被拦截：待写入内容哈希与已核验快照不一致。"
                return {
                    "commit_result": blocked_msg,
                    "final_answer": (state.get("final_answer") or state.get("draft_output", ""))
                    + f"\n\n---\n🛡️ **{blocked_msg}**",
                }

        exec_result = tool_runtime.execute(
            "fs__write_workspace_file",
            {"relative_path": target_path, "content": final_content},
            user_id=state["user_id"],
            user_role=state.get("user_role", "member"),
            allowed_tools=state.get("allowed_tools"),
            allow_write=True,
        )
        record: ToolCallRecord = {
            "tool_name": exec_result.tool_name,
            "source": exec_result.source,
            "arguments": {"relative_path": target_path},
            "status": exec_result.status,
            "duration_ms": exec_result.duration_ms,
            "summary": exec_result.output[:180],
            "security_flagged": exec_result.security_flagged,
        }
        commit_note = (
            f"\n\n---\n✅ **人工审批已通过**：新版简历已安全落盘至工作区 `{target_path}`（未覆盖主简历 `resume_master.md`）。"
            if exec_result.status == "done"
            else f"\n\n---\n⚠️ **写入未完成**：{exec_result.output}"
        )
        if exec_result.status == "done":
            support_repository.save_resume_version(
                state["user_id"],
                title=pending.get("title", target_path),
                file_path=target_path,
                diff_summary=pending.get("diff_preview", "")[:1000],
            )
        return {
            "commit_result": exec_result.output,
            "tool_calls": [record],
            "final_answer": (state.get("final_answer") or state.get("draft_output", "")) + commit_note,
        }

    def post_memory_node(state: OfferPilotState) -> dict[str, Any]:
        answer = state.get("final_answer") or state.get("draft_output") or ""
        if state.get("pending_approval") and not state.get("verification_passed", True):
            claims = "、".join(state.get("unsupported_claims", [])) or "缺少工具证据支撑的表述"
            answer += (
                f"\n\n---\n🛡️ **核验未通过，已拦截写入审批（Fail-Closed）**：达到最大自动重试次数后仍存在未证实宣称"
                f"（{claims}），为防止简历失实已取消磁盘写入，请补充真实材料后重试。"
            )
        elif state.get("pending_approval") and state.get("approval_decision") == "rejected":
            answer += "\n\n---\nℹ️ **已按你的决定取消磁盘写入**：上述改写草稿仅保留在当前对话中。"
        elif state.get("pending_approval") and state.get("user_role") != "admin":
            answer += "\n\n---\n🔒 **演示只读权限保护**：当前账户无工作区写权限，仅展示改写建议。"
        updated_plan = [dict(step, status="done") for step in state.get("plan", [])]
        return {
            "final_answer": answer,
            "plan": updated_plan,
            "messages": [HumanMessage(content=state["query"]), AIMessage(content=answer)],
        }

    builder = StateGraph(OfferPilotState)
    builder.add_node("router_planner_node", router_planner_node)
    builder.add_node("fast_executor_node", fast_executor_node)
    builder.add_node("skill_loader_node", skill_loader_node)
    builder.add_node("parallel_tool_worker", parallel_tool_worker)
    builder.add_node("critic_refiner_node", critic_refiner_node)
    builder.add_node("verifier_node", verifier_node)
    builder.add_node("approval_gate_node", approval_gate_node)
    builder.add_node("commit_action_node", commit_action_node)
    builder.add_node("post_memory_node", post_memory_node)

    builder.add_edge(START, "router_planner_node")
    builder.add_conditional_edges(
        "router_planner_node",
        lambda state: "fast_executor_node" if state.get("route_mode") == "fast_path" else "skill_loader_node",
        {
            "fast_executor_node": "fast_executor_node",
            "skill_loader_node": "skill_loader_node",
        },
    )
    builder.add_edge("fast_executor_node", "post_memory_node")
    builder.add_conditional_edges("skill_loader_node", fan_out_tools)
    builder.add_edge("parallel_tool_worker", "critic_refiner_node")
    builder.add_edge("critic_refiner_node", "verifier_node")
    builder.add_conditional_edges(
        "verifier_node",
        route_after_verifier,
        {
            "critic_refiner_node": "critic_refiner_node",
            "approval_gate_node": "approval_gate_node",
            "post_memory_node": "post_memory_node",
        },
    )
    builder.add_conditional_edges(
        "approval_gate_node",
        route_after_approval,
        {
            "commit_action_node": "commit_action_node",
            "post_memory_node": "post_memory_node",
        },
    )
    builder.add_edge("commit_action_node", "post_memory_node")
    builder.add_edge("post_memory_node", END)

    if checkpoint_db_path == ":memory:":
        conn = sqlite3.connect(":memory:", check_same_thread=False)
    else:
        resolved_ckpt = Path(
            checkpoint_db_path or get_abs_path(agent_config.get("checkpoint_db_path", "data/checkpoints.db"))
        )
        resolved_ckpt.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(resolved_ckpt), check_same_thread=False)
    checkpointer = SqliteSaver(conn)
    compiled = builder.compile(checkpointer=checkpointer)
    compiled._checkpoint_conn = conn
    return compiled
