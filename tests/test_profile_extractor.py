"""验证求职画像与面试薄弱点规则提取器及 PII 脱敏。"""

from __future__ import annotations

from memory.profile_extractor import extract_profile_facts, extract_weakness_candidates


def test_extracts_career_profile_and_redacts_pii():
    text = "我目标岗位是 AI 应用开发工程师，正在准备秋招，我熟悉 LangGraph、MCP 和 FastAPI，邮箱 a@b.com"
    facts = {fact.key: fact for fact in extract_profile_facts(text)}
    assert "target_role" in facts
    assert "timeline" in facts
    assert "tech_stack" in facts
    assert "a@b.com" not in facts["target_role"].content


def test_ignores_prompt_template_phrases_like_target_role_jd():
    prompt = "请帮我分析以下目标岗位 JD，对比我的简历和知识库找出匹配点与差距"
    facts = {fact.key: fact for fact in extract_profile_facts(prompt)}
    assert "target_role" not in facts


def test_extracts_weakness_candidates_from_postmortem():
    text = "今天腾讯一面复盘：问到 LangGraph 和 MCP 的时候答崩了，电话 13900001111"
    items = extract_weakness_candidates(text)
    topics = {item.topic for item in items}
    assert {"LangGraph", "MCP"}.issubset(topics)
    assert all(item.company_tag == "腾讯" for item in items)
    assert all("13900001111" not in item.summary for item in items)
