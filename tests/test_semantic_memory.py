"""验证 SemanticMemoryService 的结构化提取与离线规则降级能力。"""

from __future__ import annotations

from memory.semantic_memory import SemanticMemoryService


class _FailingModel:
    def invoke(self, _messages):
        raise RuntimeError("offline model unavailable")


def test_semantic_memory_falls_back_gracefully_when_model_fails():
    service = SemanticMemoryService(model=_FailingModel())
    summary = service.summarize("", [{"role": "user", "content": "准备秋招，联系 13800001111"}])
    assert "[已脱敏手机号]" in summary

    facts = service.extract_profile_facts("我的目标岗位是 AI 工程师，正在准备春招")
    assert any(fact.key == "target_role" for fact in facts)

    weaknesses = service.extract_weaknesses("字节一面复盘：Rerank 和 MCP 没答好")
    assert any(item.topic == "MCP" for item in weaknesses)
