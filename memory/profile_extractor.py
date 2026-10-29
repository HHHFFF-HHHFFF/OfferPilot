"""从用户明确表达中提取低敏感度求职画像与面试薄弱点（规则降级提取器）。"""

from __future__ import annotations

import re
from dataclasses import dataclass

from utils.document_security import redact_pii


@dataclass(frozen=True)
class ProfileFact:
    key: str
    content: str
    confidence: float = 0.9


@dataclass(frozen=True)
class WeaknessCandidate:
    topic: str
    summary: str
    company_tag: str = ""
    mastery_level: int = 2


KNOWN_TECH_KEYWORDS = (
    "LangGraph",
    "LangChain",
    "MCP",
    "RAG",
    "FastAPI",
    "Python",
    "Chroma",
    "FTS5",
    "Rerank",
    "Checkpointer",
    "HITL",
    "Skills",
    "Function Calling",
    "Tool Calling",
    "React",
    "TypeScript",
    "vLLM",
    "Docker",
)

KNOWN_COMPANIES = ("字节", "字节跳动", "腾讯", "阿里", "百度", "美团", "拼多多", "快手", "小红书", "华为")


INVALID_ROLE_FRAGMENTS = ("jd", "如下", "描述", "要求", "链接", "改写", "优化", "分析", "对比", "模板", "【")


def extract_profile_facts(text: str) -> list[ProfileFact]:
    """仅提取用户明确陈述的求职目标、技术栈与时间线，自动过滤敏感信息与指令性误匹配。"""
    sanitized, _ = redact_pii(" ".join(text.split()))
    facts: dict[str, ProfileFact] = {}

    role_match = re.search(
        r"(?:我(?:的)?)?(?:求职|目标|投递|意向)(?:的)?(?:岗位|方向|意向)\s*(?:是|为|偏向|：|:)\s*([^，。！？\n；;]{2,30})",
        sanitized,
    )
    if role_match:
        candidate = role_match.group(1).strip()
        lowered = candidate.lower()
        if candidate and not any(noise in lowered for noise in INVALID_ROLE_FRAGMENTS):
            facts["target_role"] = ProfileFact(
                key="target_role",
                content=f"目标岗位：{candidate}",
                confidence=0.92,
            )

    timeline_match = re.search(r"(秋招|春招|暑期实习|日常实习|今年\d+月|明年\d+月)", sanitized)
    if timeline_match:
        facts["timeline"] = ProfileFact(
            key="timeline",
            content=f"求职节奏：{timeline_match.group(1)}",
            confidence=0.9,
        )

    matched_tech = [kw for kw in KNOWN_TECH_KEYWORDS if kw.lower() in sanitized.lower()]
    if matched_tech and any(m in sanitized for m in ("我熟悉", "我会", "我做过", "我的技术栈", "我主要用")):
        facts["tech_stack"] = ProfileFact(
            key="tech_stack",
            content="核心技术栈：" + "、".join(matched_tech[:8]),
            confidence=0.88,
        )

    return list(facts.values())


def extract_weakness_candidates(text: str) -> list[WeaknessCandidate]:
    """从复盘文本中提取答错/薄弱的技术主题与公司标签（规则降级）。"""
    sanitized, _ = redact_pii(" ".join(text.split()))
    weak_markers = ("没答好", "答崩", "卡壳", "薄弱", "不太熟", "盲区", "不会", "答错", "被问住", "漏掉")
    if not any(marker in sanitized for marker in weak_markers):
        return []

    company_tag = next((company for company in KNOWN_COMPANIES if company in sanitized), "")
    matched_topics = [kw for kw in KNOWN_TECH_KEYWORDS if kw.lower() in sanitized.lower()]
    if not matched_topics:
        return [
            WeaknessCandidate(
                topic="面试综合表达与深挖",
                summary=sanitized[:220],
                company_tag=company_tag,
                mastery_level=2,
            )
        ]

    return [
        WeaknessCandidate(
            topic=topic,
            summary=f"复盘暴露薄弱点（{topic}）：{sanitized[:220]}",
            company_tag=company_tag,
            mastery_level=2,
        )
        for topic in matched_topics[:3]
    ]
