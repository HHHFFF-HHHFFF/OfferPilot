"""提供全局默认的 SkillsEngine 访问入口。"""

from __future__ import annotations

from skills.base import LoadedSkill, SkillMetadata
from skills.engine import SkillsEngine

_default_engine: SkillsEngine | None = None


def get_skills_engine() -> SkillsEngine:
    global _default_engine
    if _default_engine is None:
        _default_engine = SkillsEngine()
    return _default_engine


def list_registered_skills() -> list[SkillMetadata]:
    return get_skills_engine().list_skills()


def load_registered_skill(skill_id: str) -> LoadedSkill:
    return get_skills_engine().load_skill(skill_id)
