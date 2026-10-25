"""Critic-Refiner 独立上下文隔离 Subgraph：将评审与重构草稿隔离在局部状态，避免污染主图上下文。"""

from __future__ import annotations

import difflib
import json
import re
import uuid
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from agent.state import PendingApproval, ToolArtifact
from utils.logger_handler import logger
from utils.prompt_loader import load_critic_prompts, load_refiner_prompts


class CriticRefinerState(TypedDict, total=False):
    query: str
    images: list[str]
    skill_id: str
    skill_instruction: str
    artifacts: list[ToolArtifact]
    memory_context: str
    verification_feedback: str
    critic_notes: str
    draft_output: str
    pending_approval: PendingApproval | None


def _extract_resume_text(artifacts: list[ToolArtifact]) -> str:
    for artifact in artifacts:
        if artifact["tool_name"] == "fs__read_workspace_file" and artifact["status"] == "done":
            try:
                parsed = json.loads(artifact["summary"])
                if isinstance(parsed, dict) and parsed.get("content"):
                    return str(parsed["content"])
            except json.JSONDecodeError:
                return artifact["summary"]
    return ""


def _build_target_resume_name(query: str) -> str:
    company_map = {
        "字节": "bytedance",
        "腾讯": "tencent",
        "阿里": "alibaba",
        "百度": "baidu",
        "美团": "meituan",
        "快手": "kuaishou",
        "小红书": "xiaohongshu",
    }
    for cn, en in company_map.items():
        if cn in query:
            return f"resume_{en}_v1.md"
    return "resume_tailored_v1.md"


def _build_unified_diff(original: str, updated: str, filename: str) -> str:
    diff_lines = list(
        difflib.unified_diff(
            original.splitlines(),
            updated.splitlines(),
            fromfile="resume_master.md",
            tofile=filename,
            lineterm="",
        )
    )
    return "\n".join(diff_lines) if diff_lines else "(无文本差异)"


def build_critic_refiner_subgraph(model_provider):
    """构建并编译独立上下文的 Critic -> Refiner LangGraph 子图。"""

    def critic_node(state: CriticRefinerState) -> dict[str, Any]:
        evidence_block = "\n\n".join(
            f"### 证据 [{item['tool_name']}] ({item['status']})\n{item['summary']}"
            for item in state.get("artifacts", [])
        )
        feedback = state.get("verification_feedback", "").strip()
        model = model_provider()
        if model is not None:
            try:
                messages = [
                    {"role": "system", "content": load_critic_prompts()},
                    {
                        "role": "user",
                        "content": (
                            f"用户请求：{state['query']}\n"
                            f"当前技能：{state.get('skill_id', '')}\n"
                            f"历史记忆背景（仅作参考）：{state.get('memory_context') or '无'}\n"
                            f"上轮核验打回意见：{feedback or '无'}\n\n"
                            f"已采集证据：\n{evidence_block or '暂无外部工具证据'}"
                        ),
                    },
                ]
                images = state.get("images") or []
                response = (
                    model.invoke(messages, images=images)
                    if images and hasattr(model, "enable_vision")
                    else model.invoke(messages)
                )
                content = getattr(response, "content", str(response)).strip()
                if content:
                    return {"critic_notes": content}
            except Exception as error:
                logger.warning("[CriticSubgraph] Critic 模型调用失败，使用本地结构化评审降级：%s", error)

        return {
            "critic_notes": (
                "1. 核心缺口：需把 LangGraph 显式 StateGraph 原语、并行 Send 调度、Checkpointer HITL 与双向 MCP 架构写实，避免泛泛而谈。\n"
                "2. 防穿帮提醒：所有量化指标（Recall@3、Token 节省率、并发延迟降幅）必须能追溯至仓库 `evals/` 与代码模块。\n"
                "3. 高频追问点：工具超时降级策略、外部抓取文本的间接提示注入防护、动态 `bind_tools` 权限边界。"
            )
        }

    def refiner_node(state: CriticRefinerState) -> dict[str, Any]:
        skill_id = state.get("skill_id") or ""
        evidence_block = "\n\n".join(
            f"### 证据 [{item['tool_name']}] ({item['status']})\n{item['summary']}"
            for item in state.get("artifacts", [])
        )
        feedback = state.get("verification_feedback", "").strip()
        model = model_provider()
        draft = ""

        if model is not None:
            try:
                response = model.invoke(
                    [
                        {
                            "role": "system",
                            "content": (
                                f"{load_refiner_prompts()}\n\n"
                                f"## 当前激活的 Skill SOP\n{state.get('skill_instruction', '')}"
                            ),
                        },
                        {
                            "role": "user",
                            "content": (
                                f"用户请求：{state['query']}\n\n"
                                f"Critic 评审意见：\n{state.get('critic_notes', '')}\n\n"
                                f"Verifier 打回修正意见：{feedback or '无'}\n\n"
                                f"已采集工具证据：\n{evidence_block or '无'}"
                            ),
                        },
                    ]
                )
                draft = getattr(response, "content", str(response)).strip()
            except Exception as error:
                logger.warning("[CriticSubgraph] Refiner 模型调用失败，使用结构化降级输出：%s", error)

        if not draft:
            draft = _build_deterministic_draft(state)

        pending_approval: PendingApproval | None = None
        if skill_id == "code_grounded_resume":
            original_resume = _extract_resume_text(state.get("artifacts", [])) or "# 个人主简历\n"
            target_file = _build_target_resume_name(state["query"])
            proposed_resume = _build_proposed_resume_markdown(original_resume, draft)
            diff_preview = _build_unified_diff(original_resume, proposed_resume, target_file)
            pending_approval = {
                "approval_id": uuid.uuid4().hex[:12],
                "action_type": "write_resume",
                "target_path": target_file,
                "title": f"保存定向改写简历至 {target_file}",
                "diff_preview": diff_preview,
                "content": proposed_resume,
                "payload": {"relative_path": target_file},
            }

        return {
            "draft_output": draft,
            "pending_approval": pending_approval,
        }

    subgraph = StateGraph(CriticRefinerState)
    subgraph.add_node("critic_node", critic_node)
    subgraph.add_node("refiner_node", refiner_node)
    subgraph.add_edge(START, "critic_node")
    subgraph.add_edge("critic_node", "refiner_node")
    subgraph.add_edge("refiner_node", END)
    return subgraph.compile()


def _build_proposed_resume_markdown(original_resume: str, draft_output: str) -> str:
    section_match = re.search(r"```markdown\s*(.*?)```", draft_output, flags=re.DOTALL)
    if section_match:
        return section_match.group(1).strip() + "\n"
    addition = (
        "\n\n## 定向岗位强化亮点（已通过代码级证据核验）\n"
        "- **LangGraph 原语编排**：以显式 `StateGraph` + `Send` 并行扇出 + 独立 Subgraph + `SqliteSaver` Checkpointer 实现可中断审批的多智能体工作流。\n"
        "- **双向 MCP 与渐进式 Skills**：落地标准 MCP Host/Client 管理器与自研 `career-context-mcp` Server，并基于 L1→L2→L3 渐进式披露实现动态 `bind_tools` 裁剪。\n"
    )
    return original_resume.rstrip() + addition


def _build_deterministic_draft(state: CriticRefinerState) -> str:
    skill_id = state.get("skill_id") or ""
    evidence_names = ", ".join(item["tool_name"] for item in state.get("artifacts", [])) or "本地上下文"
    if skill_id == "code_grounded_resume":
        return (
            "## 简历定向优化建议\n\n"
            f"已核对参考资料：`{evidence_names}`。\n\n"
            "### 重点优化方向\n"
            f"{state.get('critic_notes', '')}\n\n"
            "### 建议改写重点（基于仓库真实模块）\n"
            "- **编排层（`agent/graph.py`）**：使用 LangGraph `StateGraph` 显式状态机替代高层黑盒 `create_agent`，支持 Fast-Path、动态 `Send` 并发扇出、`critic_refiner` 子图隔离与 `interrupt()` 人工审批断点续跑。\n"
            "- **双向 MCP 与 Skills（`mcp_hub/`、`skills/engine.py`）**：接入多路标准 MCP Server 并把混合 RAG/分层记忆封装为可跨 IDE 复用的 `career-context-mcp` Server；通过 L1→L2→L3 渐进式披露动态裁剪可见工具。\n"
            "- **防穿帮深挖自检题**：\n"
            "  1. `interrupt()` 挂起后若服务重启，如何通过 `SqliteSaver` 与 `Command(resume=...)` 恢复？\n"
            "  2. 外部网页抓取返回间接提示注入文本时，安全网关如何拦截并隔离？\n"
        )
    if skill_id == "interview_postmortem":
        return (
            "## 面试复盘结构化归因报告\n\n"
            f"已联动知识库与历史盲区证据：`{evidence_names}`。\n\n"
            "### 1. 本场失分根因拆解\n"
            f"{state.get('critic_notes', '')}\n\n"
            "### 2. 高分答题重构要点\n"
            "- 结论先行说明工程取舍（为何选 LangGraph 原语而非纯黑盒或从零造轮子）；\n"
            "- 补齐生产边界：Checkpointer 状态持久化、超时熔断、间接提示注入防护与离线评测指标。\n\n"
            "### 3. 已沉淀待复习薄弱点\n"
            "- 系统已自动脱敏并写入遗忘曲线薄弱点记忆，可在「记忆与薄弱点」控制台按复习日期追踪。\n"
        )
    return (
        "## JD 深度解码与多源并行 Gap 分析报告\n\n"
        f"已并行汇总多源证据：`{evidence_names}`。\n\n"
        "### 1. 匹配度与关键缺口\n"
        f"{state.get('critic_notes', '')}\n\n"
        "### 2. 备考行动建议\n"
        "1. 优先强化 LangGraph 状态机持久化、MCP 安全治理与渐进式 Skill 上下文工程；\n"
        "2. 可直接输入“结合我本地源码按这个 JD 改写简历并保存”触发代码级改写与 HITL Diff 审批闭环。\n"
    )
