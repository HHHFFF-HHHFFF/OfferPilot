"""渐进式披露（Progressive Disclosure）Skills 自动发现与三级加载引擎。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from skills.base import LoadedSkill, SkillMetadata


SKILLS_ROOT = Path(__file__).resolve().parent


def _parse_frontmatter(raw_text: str) -> tuple[dict[str, Any], str]:
    stripped = raw_text.lstrip("\ufeff")
    if not stripped.startswith("---"):
        raise ValueError("SKILL.md 缺少 YAML Frontmatter 头部")
    parts = stripped.split("---", 2)
    if len(parts) < 3:
        raise ValueError("SKILL.md Frontmatter 格式不完整")
    frontmatter = yaml.safe_load(parts[1]) or {}
    body = parts[2].strip()
    if not isinstance(frontmatter, dict):
        raise ValueError("SKILL.md Frontmatter 必须是键值映射")
    return frontmatter, body


class SkillsEngine:
    """扫描 skills/*/SKILL.md，提供 L1 目录、L2 按需指令与 L3 参考模板加载。"""

    def __init__(self, skills_root: str | Path | None = None):
        self.skills_root = Path(skills_root or SKILLS_ROOT).resolve()
        self._registry: dict[str, SkillMetadata] = {}
        self.reload()

    def reload(self) -> None:
        discovered: dict[str, SkillMetadata] = {}
        if self.skills_root.exists():
            for skill_file in sorted(self.skills_root.glob("*/SKILL.md")):
                raw = skill_file.read_text(encoding="utf-8")
                meta, _ = _parse_frontmatter(raw)
                skill_id = str(meta.get("skill_id") or skill_file.parent.name).strip()
                discovered[skill_id] = SkillMetadata(
                    skill_id=skill_id,
                    name=str(meta.get("name") or skill_id).strip(),
                    description=str(meta.get("description") or "").strip(),
                    allowed_tools=tuple(str(item) for item in (meta.get("allowed_tools") or [])),
                    required_mcp=tuple(str(item) for item in (meta.get("required_mcp") or [])),
                    risk_level=str(meta.get("risk_level") or "read").strip(),
                    references=tuple(str(item) for item in (meta.get("references") or [])),
                    root_dir=skill_file.parent.resolve(),
                    instruction_path=skill_file.resolve(),
                )
        self._registry = discovered

    def list_skills(self) -> list[SkillMetadata]:
        return list(self._registry.values())

    def get_metadata(self, skill_id: str) -> SkillMetadata | None:
        return self._registry.get(skill_id)

    def render_l1_catalog(self) -> str:
        """L1：仅暴露技能 ID、名称与触发说明，用于 Planner 路由决策。"""
        if not self._registry:
            return "当前无已注册技能。"
        lines = ["可用技能目录（L1 轻量元数据，命中后按需加载详细 SOP）："]
        for skill in self._registry.values():
            lines.append(
                f"- `{skill.skill_id}`（{skill.name} | 风险级别: {skill.risk_level}）：{skill.description}"
            )
        return "\n".join(lines)

    def load_skill(self, skill_id: str) -> LoadedSkill:
        """L2：按需读取完整 SKILL.md SOP 与工具白名单。"""
        metadata = self._registry.get(skill_id)
        if metadata is None:
            raise KeyError(f"未注册的 Skill：{skill_id}")
        raw = metadata.instruction_path.read_text(encoding="utf-8")
        _, body = _parse_frontmatter(raw)
        return LoadedSkill(metadata=metadata, instruction=body)

    def read_reference(self, skill_id: str, reference_path: str) -> str:
        """L3：受限路径读取 Skill 目录下的参考模板或评分量表，阻止路径穿越。"""
        metadata = self._registry.get(skill_id)
        if metadata is None:
            raise KeyError(f"未注册的 Skill：{skill_id}")
        candidate = (metadata.root_dir / reference_path).resolve()
        try:
            candidate.relative_to(metadata.root_dir)
        except ValueError as error:
            raise PermissionError(f"禁止越界读取 Skill 目录外的文件：{reference_path}") from error
        if not candidate.exists() or not candidate.is_file():
            raise FileNotFoundError(f"参考文件不存在：{reference_path}")
        return candidate.read_text(encoding="utf-8").strip()

    def render_full_all_prompts_baseline(self) -> str:
        """仅用于离线消融评测：计算全量拼接所有 SKILL.md 时的基线文本长度。"""
        blocks = []
        for skill in self._registry.values():
            loaded = self.load_skill(skill.skill_id)
            blocks.append(f"## {skill.name}\n{loaded.instruction}")
        return "\n\n".join(blocks)
