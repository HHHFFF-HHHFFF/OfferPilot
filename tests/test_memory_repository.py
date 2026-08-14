"""验证 OfferPilot 分层记忆、遗忘曲线复习间隔、隔离与压缩策略。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from storage.conversation_repository import ConversationRepository
from storage.memory_repository import MemoryRepository
from storage.support_repository import SupportRepository


def _setup_repos(tmp_path):
    db = tmp_path / "memory.db"
    support_repo = SupportRepository(db)
    support_repo.upsert_user("u1", "候选人A")
    support_repo.upsert_user("u2", "候选人B")
    conv_repo = ConversationRepository(db)
    mem_repo = MemoryRepository(db)
    return conv_repo, mem_repo


def test_working_memory_keeps_recent_messages_and_summarizes_older(tmp_path):
    conv_repo, mem_repo = _setup_repos(tmp_path)
    conv = conv_repo.create_conversation("u1", "字节面试准备")
    for idx in range(10):
        conv_repo.add_message("u1", conv.conversation_id, role="user", content=f"问题 {idx}")
    working = mem_repo.refresh_conversation_summary("u1", conv.conversation_id, retain_recent=8)
    assert len(working.recent_messages) == 8
    assert working.summarized_message_count == 2
    assert "问题 0" in working.summary


def test_weakness_spaced_repetition_versioning_and_mastery_update(tmp_path):
    _, mem_repo = _setup_repos(tmp_path)
    first = mem_repo.upsert_weakness_episode(
        "u1",
        topic="LangGraph Checkpointer",
        summary="一面问 Checkpointer 并发恢复时卡壳，联系 13812345678",
        company_tag="腾讯",
        mastery_level=3,
    )
    assert first.version == 1
    assert "[已脱敏手机号]" in first.content
    assert first.next_review_at is not None

    # 同一薄弱点再次暴露：版本升级且掌握度下降，复习间隔缩短
    second = mem_repo.upsert_weakness_episode(
        "u1",
        topic="LangGraph Checkpointer",
        summary="二面追问时间旅行仍不清晰",
        company_tag="字节",
        mastery_level=2,
    )
    assert second.memory_id == first.memory_id
    assert second.version == 2
    assert second.mastery_level == 1

    # 手动提升掌握度后复习日期推后
    bumped = mem_repo.update_memory("u1", second.memory_id, mastery_level=4)
    assert bumped is not None
    assert bumped.mastery_level == 4
    assert bumped.next_review_at > second.next_review_at

    # 跨账户隔离
    assert mem_repo.list_active_memories("u2", memory_type="weakness") == []


def test_expired_and_deleted_memories_are_excluded_from_recall(tmp_path):
    _, mem_repo = _setup_repos(tmp_path)
    item = mem_repo.upsert_profile_fact("u1", profile_key="target_role", content="目标岗位：AI 工程师")
    assert len(mem_repo.list_active_memories("u1", memory_type="profile")) == 1
    assert mem_repo.delete_user_memory("u1", item.memory_id) is True
    assert mem_repo.list_active_memories("u1", memory_type="profile") == []

    expired = mem_repo.upsert_weakness_episode("u1", topic="过期考点", summary="测试过期", ttl_days=-1)
    assert mem_repo.compact_memories() >= 1
    assert all(m.memory_id != expired.memory_id for m in mem_repo.list_active_memories("u1"))
