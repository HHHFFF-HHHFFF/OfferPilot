"""Critic-Refiner 独立上下文隔离 Subgraph：将评审与重构草稿隔离在局部状态，避免污染主图上下文。

安全约束（Fail-Closed）：
- 绝不在模型不可用或格式解析失败时向简历注入写死的模板经历；
- 仅当模型输出了合法的 ```markdown 候选简历正文时，才生成带 SHA-256 摘要与证据来源的待审批卡片。
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
import uuid
from typing import Any, TypedDict

from langgraph.config import get_stream_writer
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
    conversation_history: list[dict[str, str]]
    verification_feedback: str
    critic_notes: str
    draft_output: str
    pending_approval: PendingApproval | None


def _render_conversation_history(
    history: list[dict[str, str]] | None,
    *,
    max_messages: int = 6,
    max_chars_per_msg: int = 2000,
) -> str:
    if not history:
        return "无"
    lines: list[str] = []
    for item in history[-max_messages:]:
        role = item.get("role")
        content = str(item.get("content") or "").strip()
        if role not in {"user", "assistant"} or not content:
            continue
        if len(content) > max_chars_per_msg:
            content = content[:max_chars_per_msg] + "\n…（已截断）"
        speaker = "用户" if role == "user" else "助手"
        lines.append(f"[{speaker}] {content}")
    return "\n\n".join(lines) if lines else "无"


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


def _collect_evidence_sources(artifacts: list[ToolArtifact]) -> list[str]:
    sources: list[str] = []
    for item in artifacts:
        if item.get("status") != "done":
            continue
        label = f"{item['tool_name']} ({item.get('source', 'local')})"
        if label not in sources:
            sources.append(label)
    return sources


def _compute_content_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]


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


def _extract_fenced_resume_markdown(draft_output: str) -> str | None:
    """严格提取模型输出中的 markdown 候选简历代码块；缺失或过短时返回 None（Fail-Closed）。"""
    section_match = re.search(
        r"```(?:markdown|md)\s*\n(.*?)```",
        draft_output,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if section_match is None:
        return None
    candidate = section_match.group(1).strip()
    if len(candidate) < 20:
        return None
    return candidate + "\n"


def _build_offline_notice(state: CriticRefinerState, *, error_detail: str = "") -> str:
    """当在线模型未配置或调用失败时，只诚实汇报已采集到的工具证据，不捏造任何简历经历。"""
    skill_id = state.get("skill_id") or ""
    sources = _collect_evidence_sources(state.get("artifacts", []))
    sources_text = "、".join(f"`{src}`" for src in sources) if sources else "无"
    reason_line = (
        f"模型调用异常：`{error_detail}`。"
        if error_detail
        else "当前未配置可用的在线大模型 API Key，处于离线演示模式。"
    )

    if skill_id == "code_grounded_resume":
        return (
            "## 未生成简历改写审批（Fail-Closed 保护）\n\n"
            f"- **原因**：{reason_line}\n"
            f"- **已采集参考证据**：{sources_text}\n"
            "- **安全策略**：为避免捏造个人经历或覆盖真实项目细节，系统在无法由模型基于证据生成完整改写稿时，"
            "不会自动注入模板经历，也不会创建写盘审批卡片。\n"
            "- **下一步**：请前往左侧「模型与个人设置」配置 API Key 并点击测试连接，然后重新发起改写。"
        )
    if skill_id == "interview_postmortem":
        return (
            "## 面试复盘未完成深度归因（离线模式）\n\n"
            f"- **原因**：{reason_line}\n"
            f"- **已检索参考证据**：{sources_text}\n"
            "- **说明**：当前仅完成多源资料检索，尚未由大模型生成结构化归因与高分答案重构；"
            "薄弱点记忆仅在后续提取器命中真实失分表述时才会入库，不会提前虚报写入。\n"
            "- **下一步**：请在「模型与个人设置」接入在线模型后重新复盘。"
        )
    return (
        "## 岗位诊断未完成深度生成（离线模式）\n\n"
        f"- **原因**：{reason_line}\n"
        f"- **已并行拉取证据**：{sources_text}\n"
        "- **下一步**：多路只读工具已完成数据拉取；请在「模型与个人设置」配置可用模型后重新生成完整匹配矩阵与行动清单。"
    )


def build_critic_refiner_subgraph(model_provider):
    """构建并编译独立上下文的 Critic -> Refiner LangGraph 子图。"""

    def critic_node(state: CriticRefinerState) -> dict[str, Any]:
        artifacts = state.get("artifacts", [])
        skill_id = state.get("skill_id") or ""
        # 分级治理：仅高风险写盘任务（简历定向改写）执行独立 Critic 前置挑刺调用；
        # 只读分析任务（JD 诊断 / 面试复盘）跳过阻塞式前置调用，直接交由强模型流式直出以降低首字延迟并释放推理空间。
        if skill_id != "code_grounded_resume":
            sources = _collect_evidence_sources(artifacts)
            return {
                "critic_notes": (
                    f"只读分析模式：已并行拉取多源证据（{', '.join(sources) if sources else '本地上下文'}），"
                    "由主模型直接结合验收标准自由组织高信号分析。"
                )
            }

        evidence_block = "\n\n".join(
            f"### 证据 [{item['tool_name']}] ({item['status']})\n{item['summary']}"
            for item in artifacts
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
                            f"用户当前请求：{state['query']}\n"
                            f"当前技能：{state.get('skill_id', '')}\n"
                            f"同会话前序多轮对话：\n{_render_conversation_history(state.get('conversation_history'))}\n\n"
                            f"长期记忆背景（仅作参考）：{state.get('memory_context') or '无'}\n"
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
                logger.warning("[CriticSubgraph] Critic 模型调用失败：%s", error)

        sources = _collect_evidence_sources(artifacts)
        return {
            "critic_notes": (
                f"已完成多源证据采集（有效来源：{', '.join(sources) if sources else '无'}）。"
                "离线降级模式下仅保留客观证据检查，不补充任何未经证实的个人项目经历。"
            )
        }

    def refiner_node(state: CriticRefinerState) -> dict[str, Any]:
        skill_id = state.get("skill_id") or ""
        artifacts = state.get("artifacts", [])
        evidence_block = "\n\n".join(
            f"### 证据 [{item['tool_name']}] ({item['status']})\n{item['summary']}"
            for item in artifacts
        )
        feedback = state.get("verification_feedback", "").strip()
        model = model_provider()
        draft = ""
        model_error = ""

        if model is not None:
            try:
                refiner_messages = [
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
                            f"用户当前请求：{state['query']}\n\n"
                            f"同项目共享记忆与个人背景（跨会话演进沉淀，请直接衔接）：\n"
                            f"{state.get('memory_context') or '无'}\n\n"
                            f"同会话前序多轮对话（若用户追问或延续上轮 JD/简历，请务必衔接上下文）：\n"
                            f"{_render_conversation_history(state.get('conversation_history'))}\n\n"
                            f"前置分析要点（仅作内部参考，禁止在输出中提及 Critic/Refiner/Verifier）：\n"
                            f"{state.get('critic_notes', '')}\n\n"
                            f"补充修正要求（仅作内部参考，禁止在输出中提及打回/修正项）：\n"
                            f"{feedback or '无'}\n\n"
                            f"已采集的候选人真实资料与外部参考：\n{evidence_block or '无'}"
                        ),
                    },
                ]
                writer = None
                try:
                    writer = get_stream_writer()
                except Exception:
                    writer = None

                if hasattr(model, "stream_invoke") and writer is not None:
                    if feedback:
                        writer({"type": "answer_reset", "content": ""})
                    parts: list[str] = []
                    for token in model.stream_invoke(refiner_messages):
                        parts.append(token)
                        writer(
                            {
                                "type": "answer_delta",
                                "agent": skill_id or "offerpilot",
                                "content": token,
                            }
                        )
                    draft = "".join(parts).strip()
                else:
                    response = model.invoke(refiner_messages)
                    draft = getattr(response, "content", str(response)).strip()
            except Exception as error:
                model_error = str(error)
                logger.warning("[CriticSubgraph] Refiner 模型调用失败：%s", error)

        if not draft:
            return {
                "draft_output": _build_offline_notice(state, error_detail=model_error),
                "pending_approval": None,
            }

        pending_approval: PendingApproval | None = None
        if skill_id == "code_grounded_resume":
            proposed_resume = _extract_fenced_resume_markdown(draft)
            if proposed_resume is None:
                draft = (
                    draft.rstrip()
                    + "\n\n---\nℹ️ **未触发写盘审批（Fail-Closed）**：模型回复中未包含标准的 "
                    "```markdown 完整简历代码块，系统已跳过文件写入审批以避免生成不完整或错位内容。"
                )
            else:
                original_resume = _extract_resume_text(artifacts) or "# 个人主简历\n"
                target_file = _build_target_resume_name(state["query"])
                diff_preview = _build_unified_diff(original_resume, proposed_resume, target_file)
                pending_approval = {
                    "approval_id": uuid.uuid4().hex[:12],
                    "action_type": "write_resume",
                    "target_path": target_file,
                    "title": f"保存定向改写简历至 {target_file}",
                    "diff_preview": diff_preview,
                    "content": proposed_resume,
                    "content_hash": _compute_content_hash(proposed_resume),
                    "verification_mode": "pending",
                    "verification_feedback": "",
                    "evidence_sources": _collect_evidence_sources(artifacts),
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
