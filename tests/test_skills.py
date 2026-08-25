"""验证渐进式披露 Skills 引擎（L1 目录、L2 按需加载、L3 参考模板与越界防护）。"""

from __future__ import annotations

import pytest

from skills.engine import SkillsEngine


def test_skills_engine_discovers_all_offerpilot_skills():
    engine = SkillsEngine()
    skill_ids = {skill.skill_id for skill in engine.list_skills()}
    assert {"jd_gap_analysis", "code_grounded_resume", "interview_postmortem"}.issubset(skill_ids)


def test_l1_catalog_saves_significant_prompt_size_over_full_baseline():
    engine = SkillsEngine()
    l1_text = engine.render_l1_catalog()
    full_text = engine.render_full_all_prompts_baseline()
    assert len(l1_text) < len(full_text) * 0.45


def test_l2_load_skill_and_l3_reference_with_path_guard():
    engine = SkillsEngine()
    loaded = engine.load_skill("code_grounded_resume")
    assert loaded.metadata.risk_level == "write"
    assert "fs__write_workspace_file" in loaded.metadata.allowed_tools
    assert "STAR" in loaded.instruction

    ref = engine.read_reference("code_grounded_resume", "references/star_checklist.md")
    assert "Evidence Grounding" in ref

    with pytest.raises(PermissionError):
        engine.read_reference("code_grounded_resume", "../../config/agent.yml")
