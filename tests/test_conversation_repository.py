from storage.conversation_repository import ConversationRepository
from storage.support_repository import SupportRepository


def build_repository(tmp_path):
    support_repository = SupportRepository(tmp_path / "offerpilot.db")
    support_repository.upsert_user("u-1", "候选人一", "AI 应用开发工程师")
    support_repository.upsert_user("u-2", "候选人二", "AI Agent 工程师")
    return ConversationRepository(support_repository.database_path)


def test_conversation_messages_are_persisted_and_ordered(tmp_path):
    repository = build_repository(tmp_path)
    conversation = repository.create_conversation("u-1", "  字节 AI 工程师 JD 分析  ")
    repository.add_message(
        "u-1",
        conversation.conversation_id,
        role="user",
        content="帮我分析这份 LangGraph 岗位 JD",
    )
    repository.add_message(
        "u-1",
        conversation.conversation_id,
        role="assistant",
        content="已完成多源并行匹配分析。",
        traces=["已激活 jd_gap_analysis Skill。"],
        agent="jd_gap_analysis",
    )

    summary, messages = repository.get_conversation("u-1", conversation.conversation_id)

    assert summary.title == "字节 AI 工程师 JD 分析"
    assert [message.role for message in messages] == ["user", "assistant"]
    assert messages[-1].traces == ["已激活 jd_gap_analysis Skill。"]
    assert repository.list_conversations("u-1")[0].preview == "已完成多源并行匹配分析。"


def test_conversation_isolated_by_user(tmp_path):
    repository = build_repository(tmp_path)
    conversation = repository.create_conversation("u-1", "候选人一的会话")

    assert repository.get_conversation("u-2", conversation.conversation_id) is None
    assert not repository.delete_conversation("u-2", conversation.conversation_id)
    assert repository.delete_conversation("u-1", conversation.conversation_id)
    assert repository.get_conversation("u-1", conversation.conversation_id) is None
