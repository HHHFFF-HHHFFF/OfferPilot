"""渐进式 Skill 数据模型定义。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class SkillMetadata:
    """L1 轻量元数据：常驻规划 Prompt，最小化 Input Token 占用。"""

    skill_id: str
    name: str
    description: str
    allowed_tools: tuple[str, ...]
    required_mcp: tuple[str, ...]
    risk_level: str
    references: tuple[str, ...]
    root_dir: Path
    instruction_path: Path


@dataclass(frozen=True)
class LoadedSkill:
    """L2 完整技能载荷：按需激活后注入执行节点并收窄工具白名单。"""

    metadata: SkillMetadata
    instruction: str
