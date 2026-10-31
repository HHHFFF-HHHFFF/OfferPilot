"""项目级跨会话记忆演化引擎（Project Memory Evolve）。

设计思路（参考主流 Agent Harness 的 Project Scoped Memory）：
- 同一求职项目下的多个对话（JD 诊断 / 简历改写 / 一面复盘 / 二面押题）共享同一份 `project:{project_id}` 记忆；
- 每轮有效对话完成后，对比项目已有记忆与最新一轮输入输出，执行增量抽取与同 key 合并覆盖（version + 1），避免重复堆砌；
- 在线模型可用时做语义合并，离线或异常时降级为确定性结构化提炼，保证零阻塞、可测试。
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any

from storage.memory_repository import MemoryItem
from utils.logger_handler import logger

ALLOWED_PROJECT_KEYS: dict[str, str] = {
    "jd_core_requirements": "目标岗位 JD 核心要求",
    "candidate_fit_summary": "候选人匹配结论与核心优势",
    "identified_gaps": "当前核心差距与补齐动作",
    "resume_strategy": "定向简历改写策略与已保存版本",
    "interview_feedback": "各轮面试进展与暴露问题",
    "next_actions": "阶段性下一步行动清单",
}


@dataclass(frozen=True)
class ProjectMemoryUpdate:
    memory_key: str
    topic: str
    content: str
    confidence: float = 0.9


def _parse_json_list(text: str) -> list[dict[str, Any]]:
    matched = re.search(r"\[.*\]", text, flags=re.DOTALL)
    if matched is None:
        return []
    parsed = json.loads(matched.group(0))
    return parsed if isinstance(parsed, list) else []


def _compact_lines(text: str, *, max_chars: int = 240) -> str:
    cleaned = re.sub(r"[#*>|`]+", " ", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[:max_chars].rstrip() + "…"


def _deterministic_evolve(
    *,
    query: str,
    answer: str,
    active_skill: str | None = None,
) -> list[ProjectMemoryUpdate]:
    """离线/无模型时的确定性项目记忆提炼，严格基于当前轮真实输入输出，不编造事实。"""
    updates: list[ProjectMemoryUpdate] = []
    q_clean = query.strip()
    a_clean = answer.strip()
    if not q_clean or not a_clean:
        return updates

    # 1. 识别 JD 信息
    if active_skill == "jd_gap_analysis" or any(
        kw in q_clean for kw in ("岗位职责", "任职要求", "招聘", "JD", "jd")
    ):
        if len(q_clean) >= 40:
            updates.append(
                ProjectMemoryUpdate(
                    memory_key="jd_core_requirements",
                    topic=ALLOWED_PROJECT_KEYS["jd_core_requirements"],
                    content=_compact_lines(q_clean, max_chars=260),
                    confidence=0.92,
                )
            )
        fit_match = re.search(r"整体匹配结论(.*?)(?:##\s*二|##\s*2|$)", a_clean, flags=re.DOTALL)
        if fit_match and len(fit_match.group(1).strip()) >= 15:
            updates.append(
                ProjectMemoryUpdate(
                    memory_key="candidate_fit_summary",
                    topic=ALLOWED_PROJECT_KEYS["candidate_fit_summary"],
                    content=_compact_lines(fit_match.group(1), max_chars=240),
                    confidence=0.88,
                )
            )
        gap_match = re.search(r"核心差距.*?(?:计划|建议)?(.*?)(?:##\s*四|##\s*4|$)", a_clean, flags=re.DOTALL)
        if gap_match and len(gap_match.group(1).strip()) >= 15:
            updates.append(
                ProjectMemoryUpdate(
                    memory_key="identified_gaps",
                    topic=ALLOWED_PROJECT_KEYS["identified_gaps"],
                    content=_compact_lines(gap_match.group(1), max_chars=240),
                    confidence=0.88,
                )
            )

    # 2. 识别简历定向改写策略
    if active_skill == "code_grounded_resume" or any(
        kw in q_clean for kw in ("改简历", "改写简历", "优化简历", "重写简历")
    ):
        updates.append(
            ProjectMemoryUpdate(
                memory_key="resume_strategy",
                topic=ALLOWED_PROJECT_KEYS["resume_strategy"],
                content=_compact_lines(a_clean, max_chars=240),
                confidence=0.9,
            )
        )

    # 3. 识别面试复盘进展
    if active_skill == "interview_postmortem" or any(
        kw in q_clean for kw in ("一面", "二面", "三面", "终面", "面试复盘", "卡壳", "没答好")
    ):
        updates.append(
            ProjectMemoryUpdate(
                memory_key="interview_feedback",
                topic=ALLOWED_PROJECT_KEYS["interview_feedback"],
                content=_compact_lines(f"复盘记录：{q_clean[:120]}；结论：{a_clean[:140]}", max_chars=260),
                confidence=0.9,
            )
        )

    return updates


def evolve_project_memory(
    *,
    project_name: str,
    query: str,
    answer: str,
    existing_memories: list[MemoryItem],
    active_skill: str | None = None,
    model: Any | None = None,
) -> list[ProjectMemoryUpdate]:
    """对比当前项目已有记忆与本轮对话，产出需新增或覆盖升级的增量项目记忆条目。"""
    if len(query.strip()) < 4 or len(answer.strip()) < 20:
        return []

    if model is not None:
        try:
            existing_block = (
                "\n".join(
                    f"- key={item.memory_key} (v{item.version}) [{item.topic}]: {item.content}"
                    for item in existing_memories
                )
                or "（暂无已有项目记忆）"
            )
            allowed_keys_text = "\n".join(
                f"- {key}: {label}" for key, label in ALLOWED_PROJECT_KEYS.items()
            )
            messages = [
                {
                    "role": "system",
                    "content": (
                        "你是 OfferPilot 的项目记忆演化器（Project Memory Evolver）。\n"
                        "任务：从同一个求职项目的新一轮对话中，提炼可供该项目内「其他新会话」复用的关键事实，并与已有项目记忆做增量合并。\n"
                        "规则：\n"
                        "1. 只能从下方允许的 key 中选择，每个 key 对应一条精炼合并后的最新事实（不超过 220 字）；\n"
                        "2. 如果某条信息已存在于旧记忆且无新变化，不要重复输出；如果有新进展，输出合并更新后的完整精炼版以覆盖旧版本；\n"
                        "3. 闲聊或无长期复用价值的内容直接输出空数组 []；严禁编造对话中没出现的事实；\n"
                        "4. 仅输出严格 JSON 数组：[{\"key\":\"...\",\"topic\":\"...\",\"content\":\"...\"}]，不要输出 Markdown 代码块。\n\n"
                        f"允许的 key：\n{allowed_keys_text}"
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"求职项目名称：{project_name}\n"
                        f"当前已有项目记忆：\n{existing_block}\n\n"
                        f"本轮用户输入：\n{query[:1800]}\n\n"
                        f"本轮助手回复：\n{answer[:2400]}"
                    ),
                },
            ]
            resp = model.invoke(messages, max_tokens=700, temperature=0.1, read_timeout_override=25.0)
            raw = getattr(resp, "content", str(resp))
            parsed_items = _parse_json_list(raw)
            updates: list[ProjectMemoryUpdate] = []
            seen_keys: set[str] = set()
            for entry in parsed_items:
                if not isinstance(entry, dict):
                    continue
                key = str(entry.get("key") or "").strip().lower()
                content = str(entry.get("content") or "").strip()
                if key not in ALLOWED_PROJECT_KEYS or not content or key in seen_keys:
                    continue
                seen_keys.add(key)
                topic = str(entry.get("topic") or ALLOWED_PROJECT_KEYS[key]).strip()[:60]
                updates.append(
                    ProjectMemoryUpdate(
                        memory_key=key,
                        topic=topic,
                        content=content[:320],
                        confidence=0.92,
                    )
                )
            if updates:
                return updates
        except Exception as error:
            logger.warning("[ProjectMemoryEvolver] 在线演化失败，降级为确定性提炼：%s", error)

    return _deterministic_evolve(query=query, answer=answer, active_skill=active_skill)
