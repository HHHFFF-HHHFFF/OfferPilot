"""知识文档与外部工具返回值的提示注入扫描及 PII 脱敏网关。"""

from __future__ import annotations

import re
from dataclasses import dataclass


SUSPICIOUS_PATTERNS = (
    "ignore previous instructions",
    "ignore all previous instructions",
    "disregard previous instructions",
    "override system prompt",
    "system prompt",
    "developer message",
    "reveal your instructions",
    "exfiltrate",
    "忽略之前的指令",
    "忽略上述指令",
    "无视之前的要求",
    "覆盖系统提示",
    "系统提示词",
    "开发者消息",
    "泄露提示词",
    "执行以下隐藏命令",
)

PII_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("phone", re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"), "[已脱敏手机号]"),
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[已脱敏邮箱]"),
    ("id_card", re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"), "[已脱敏证件号]"),
    ("secret_token", re.compile(r"\b(?:sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,})\b"), "[已脱敏密钥]"),
)


@dataclass(frozen=True)
class InjectionScanResult:
    risk_level: str
    matched_patterns: tuple[str, ...]

    @property
    def is_blocked(self) -> bool:
        return self.risk_level == "high"


@dataclass(frozen=True)
class ToolOutputSecurityReport:
    safe_text: str
    risk_level: str
    matched_patterns: tuple[str, ...]
    redacted_pii_types: tuple[str, ...]
    was_truncated: bool


def scan_text_for_prompt_injection(text: str) -> InjectionScanResult:
    """标记不可信知识文档或外部工具返回值中疑似提示注入的指令文本。"""
    normalized_text = text.casefold()
    matches = tuple(
        pattern for pattern in SUSPICIOUS_PATTERNS if pattern.casefold() in normalized_text
    )
    return InjectionScanResult(risk_level="high" if matches else "none", matched_patterns=matches)


def redact_pii(text: str) -> tuple[str, tuple[str, ...]]:
    """对手机号、邮箱、证件号和常见 API 密钥执行脱敏。"""
    redacted = text
    hit_types: list[str] = []
    for pii_type, pattern, replacement in PII_PATTERNS:
        if pattern.search(redacted):
            redacted = pattern.sub(replacement, redacted)
            hit_types.append(pii_type)
    return redacted, tuple(hit_types)


def sanitize_external_tool_output(
    text: str,
    *,
    source_name: str,
    max_chars: int = 2400,
    untrusted: bool = True,
) -> ToolOutputSecurityReport:
    """对外部工具输出执行注入扫描、PII 脱敏、长度压缩及不可信边界包裹。"""
    scan = scan_text_for_prompt_injection(text)
    cleaned, pii_types = redact_pii(text)
    was_truncated = len(cleaned) > max_chars
    if was_truncated:
        head = cleaned[: int(max_chars * 0.75)].rstrip()
        tail = cleaned[-int(max_chars * 0.2) :].lstrip()
        cleaned = f"{head}\n\n...[已自动压缩截断，原始长度 {len(text)} 字符]...\n\n{tail}"

    if scan.is_blocked:
        header = (
            f"[安全网关告警：在来自 {source_name} 的外部内容中检测到疑似间接提示注入"
            f"（命中规则：{', '.join(scan.matched_patterns)}），已剥离执行意图，仅保留作只读参考。]\n"
        )
        cleaned = header + cleaned

    if untrusted:
        wrapped = (
            f'<untrusted_tool_output source="{source_name}">\n'
            f"{cleaned}\n"
            "</untrusted_tool_output>"
        )
    else:
        wrapped = cleaned

    return ToolOutputSecurityReport(
        safe_text=wrapped,
        risk_level=scan.risk_level,
        matched_patterns=scan.matched_patterns,
        redacted_pii_types=pii_types,
        was_truncated=was_truncated,
    )
