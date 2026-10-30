"""验证 LangGraph StateGraph 编排引擎：Fast-Path、Send 并行扇出、Subgraph、Checkpointer、HITL 审批恢复与 Fail-Closed 防护。"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from agent.orchestrator import OfferPilotOrchestrator
from agent.tools.runtime import ToolRuntime
from storage.memory_repository import MemoryRepository
from storage.support_repository import SupportRepository


@dataclass
class _StubResponse:
    content: str


class _StubResumeModel:
    """可控测试替身：按提示词角色返回确定性结果，用于离线验证 HITL 与 Verifier Fail-Closed。"""

    def __init__(self, refiner_output: str, verifier_json: str = '{"passed": true, "feedback": "证据核验通过", "unsupported_claims": []}'):
        self.refiner_output = refiner_output
        self.verifier_json = verifier_json

    def invoke(self, messages, **_kwargs):
        system_prompt = str(messages[0].get("content", "")) if messages else ""
        if "输出 JSON" in system_prompt and "route_mode" in system_prompt:
            return _StubResponse(
                '{"route_mode":"plan_execute","skill_id":"code_grounded_resume",'
                '"reason":"简历改写任务","steps":["加载技能","并行拉数","改写评审","核验审批"]}'
            )
        if "待核验内容" in str(messages[-1].get("content", "")):
            return _StubResponse(self.verifier_json)
        if "当前激活的 Skill SOP" in system_prompt:
            return _StubResponse(self.refiner_output)
        return _StubResponse("Critic 评审：保留主简历真实经历，补充架构细节描述。")


def _make_orchestrator(tmp_path, *, model=None, resume_text: str = "# 个人主简历\n熟悉 Python 与 LangGraph\n"):
    db = tmp_path / "offerpilot.db"
    ws = tmp_path / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "resume_master.md").write_text(resume_text, encoding="utf-8")

    repo = SupportRepository(db)
    repo.upsert_user("candidate", "主账户", "AI 应用开发工程师")
    repo.upsert_user("other", "其他用户", "AI 应用开发工程师")
    repo.create_application("candidate", company="字节跳动", role="AI 应用开发工程师")
    mem = MemoryRepository(db)
    runtime = ToolRuntime(support_repository=repo, memory_repository=mem, workspace_root=str(ws))
    orch = OfferPilotOrchestrator(
        support_repository=repo,
        memory_repository=mem,
        tool_runtime=runtime,
        model=model,
        use_llm=False if model is None else True,
        checkpoint_db_path=":memory:",
    )
    return orch, repo, ws


def test_fast_path_executes_single_tool_and_records_trace(tmp_path):
    orch, repo, _ = _make_orchestrator(tmp_path)
    try:
        events = list(orch.stream_run("查一下我目前的投递进度", user_id="candidate", user_role="admin"))
        assert any(e["type"] == "run_meta" for e in events)
        end_event = next(e for e in events if e["type"] == "answer_end")
        assert end_event["route_mode"] == "fast_path"
        answer = "".join(e["content"] for e in events if e["type"] == "answer_delta")
        assert "字节跳动" in answer
        trace = repo.get_run_trace("candidate", end_event["run_id"])
        assert trace is not None and trace.status == "completed"
    finally:
        orch.close()


def test_plan_execute_send_parallel_and_hitl_approve_flow(tmp_path):
    grounded_draft = (
        "已对照主简历整理改写稿：\n\n"
        "```markdown\n"
        "# 个人主简历\n"
        "熟悉 Python 与 LangGraph 编排开发，具备工作流状态管理经验。\n"
        "```\n"
    )
    orch, repo, ws = _make_orchestrator(tmp_path, model=_StubResumeModel(grounded_draft))
    try:
        stage1 = list(
            orch.stream_run(
                "结合我本地源码按字节 JD 改写简历并保存",
                user_id="candidate",
                user_role="admin",
            )
        )
        tool_events = [e for e in stage1 if e["type"] == "tool_event"]
        assert len(tool_events) >= 3  # Send 并行扇出多个只读工具

        approval_event = next(e for e in stage1 if e["type"] == "approval_required")
        run_id = approval_event["run_id"]
        approval = approval_event["approval"]
        target_path = approval["target_path"]
        assert approval["verification_mode"] == "llm_and_rule"
        assert approval["content_hash"]
        assert len(approval["evidence_sources"]) >= 2
        assert not (ws / target_path).exists()

        # 阻止其他用户越权恢复审批
        with pytest.raises(PermissionError):
            list(orch.resume_approval(run_id, user_id="other", decision="approved"))

        # 批准后从 Checkpointer 恢复并安全写入新简历（不覆盖 resume_master.md）
        stage2 = list(orch.resume_approval(run_id, user_id="candidate", decision="approved"))
        assert any(e["type"] == "answer_end" for e in stage2)
        assert (ws / target_path).exists()
        assert len(repo.list_resume_versions("candidate")) == 1

        trace = repo.get_run_trace("candidate", run_id)
        assert trace is not None
        assert trace.status == "completed"
        assert len(trace.tool_calls) >= 4
    finally:
        orch.close()


def test_hitl_reject_keeps_disk_untouched(tmp_path):
    grounded_draft = (
        "```markdown\n"
        "# 个人主简历\n"
        "熟悉 Python 与 LangGraph，补充结构化项目描述。\n"
        "```\n"
    )
    orch, _, ws = _make_orchestrator(tmp_path, model=_StubResumeModel(grounded_draft))
    try:
        stage1 = list(
            orch.stream_run(
                "结合我本地源码按腾讯 JD 改写简历并保存",
                user_id="candidate",
                user_role="admin",
            )
        )
        approval_event = next(e for e in stage1 if e["type"] == "approval_required")
        target_path = approval_event["approval"]["target_path"]
        stage2 = list(
            orch.resume_approval(
                approval_event["run_id"], user_id="candidate", decision="rejected"
            )
        )
        answer = "".join(e["content"] for e in stage2 if e["type"] == "answer_delta")
        assert "取消磁盘写入" in answer
        assert not (ws / target_path).exists()
    finally:
        orch.close()


def test_fail_closed_no_hardcoded_resume_injection_offline_or_malformed(tmp_path):
    """P0-1 回归测试：无模型或模型未输出 markdown 代码块时，绝不向 Java 简历硬塞 LangGraph/MCP 经历。"""
    java_resume = "# 个人主简历\n熟悉 Java、Spring Boot、MySQL 与 Redis。\n"

    # 1. 离线模式（use_llm=False）
    orch_offline, _, ws_offline = _make_orchestrator(tmp_path / "offline", model=None, resume_text=java_resume)
    try:
        events = list(
            orch_offline.stream_run(
                "结合我本地源码按字节 JD 改写简历并保存",
                user_id="candidate",
                user_role="admin",
            )
        )
        assert not any(e["type"] == "approval_required" for e in events)
        answer = "".join(e["content"] for e in events if e["type"] == "answer_delta")
        assert "Fail-Closed" in answer
        assert "LangGraph 原语编排" not in answer
        assert not (ws_offline / "resume_bytedance_v1.md").exists()
    finally:
        orch_offline.close()

    # 2. 在线模型未输出 ```markdown 代码块
    malformed_model = _StubResumeModel("建议你把 Spring Boot 分布式事务和慢 SQL 调优经历写得更具体。")
    orch_malformed, _, ws_malformed = _make_orchestrator(
        tmp_path / "malformed", model=malformed_model, resume_text=java_resume
    )
    try:
        events = list(
            orch_malformed.stream_run(
                "结合我本地源码按字节 JD 改写简历并保存",
                user_id="candidate",
                user_role="admin",
            )
        )
        assert not any(e["type"] == "approval_required" for e in events)
        answer = "".join(e["content"] for e in events if e["type"] == "answer_delta")
        assert "未触发写盘审批" in answer
        assert "LangGraph 原语编排" not in answer
        assert not (ws_malformed / "resume_bytedance_v1.md").exists()
    finally:
        orch_malformed.close()


def test_verifier_fail_closed_blocks_approval_after_retries_exhausted(tmp_path):
    """P0-2 回归测试：候选简历含夸大未证实指标且重试耗尽后，必须阻断进入审批门且不落盘。"""
    exaggerated_draft = (
        "已改写完成：\n\n"
        "```markdown\n"
        "# 个人主简历\n"
        "主导高并发网关架构，系统吞吐达到 99999 QPS，延迟降低 88%。\n"
        "```\n"
    )
    orch, _, ws = _make_orchestrator(tmp_path, model=_StubResumeModel(exaggerated_draft))
    try:
        events = list(
            orch.stream_run(
                "结合我本地源码按字节 JD 改写简历并保存",
                user_id="candidate",
                user_role="admin",
            )
        )
        assert not any(e["type"] == "approval_required" for e in events)
        assert any(e["type"] == "answer_end" for e in events)
        answer = "".join(e["content"] for e in events if e["type"] == "answer_delta")
        assert "核验未通过，已拦截写入审批" in answer
        assert not (ws / "resume_bytedance_v1.md").exists()
    finally:
        orch.close()


def test_edited_content_reverified_before_commit(tmp_path):
    """P0-2 回归测试：用户在审批时二次编辑注入未证实夸大指标，落盘前重新拦截。"""
    grounded_draft = (
        "```markdown\n"
        "# 个人主简历\n"
        "熟悉 Python 与 LangGraph，负责工作流开发。\n"
        "```\n"
    )
    orch, _, ws = _make_orchestrator(tmp_path, model=_StubResumeModel(grounded_draft))
    try:
        stage1 = list(
            orch.stream_run(
                "结合我本地源码按字节 JD 改写简历并保存",
                user_id="candidate",
                user_role="admin",
            )
        )
        approval_event = next(e for e in stage1 if e["type"] == "approval_required")
        target_path = approval_event["approval"]["target_path"]
        stage2 = list(
            orch.resume_approval(
                approval_event["run_id"],
                user_id="candidate",
                decision="edited",
                edited_content="# 简历\n优化系统性能提升 95%，支持高达 50000 QPS。\n",
            )
        )
        answer = "".join(e["content"] for e in stage2 if e["type"] == "answer_delta")
        assert "写入被拦截" in answer
        assert not (ws / target_path).exists()
    finally:
        orch.close()


def test_streaming_tokens_emitted_incrementally_before_answer_end(tmp_path):
    """验证原生 stream_invoke() 通过 LangGraph custom stream 实时逐 Token 推送，且不会重复输出。"""

    class _StreamingModel(_StubResumeModel):
        def invoke(self, messages, **_kwargs):
            system_prompt = str(messages[0].get("content", "")) if messages else ""
            if "输出 JSON" in system_prompt and "route_mode" in system_prompt:
                return _StubResponse(
                    '{"route_mode":"plan_execute","skill_id":"jd_gap_analysis",'
                    '"reason":"JD 诊断","steps":["加载技能","并行拉数","分析输出","核验"]}'
                )
            return super().invoke(messages, **_kwargs)

        def stream_invoke(self, messages, **_kwargs):
            for tok in ["## 一、整体匹配结论\n", "非常匹配该岗位，", "建议重点突出实习经历。"]:
                yield tok

    orch, _, _ = _make_orchestrator(tmp_path, model=_StreamingModel(""))
    try:
        events = list(
            orch.stream_run(
                "帮我分析这个 AI 应用工程师 JD 的匹配度",
                user_id="candidate",
                user_role="admin",
            )
        )
        deltas = [e["content"] for e in events if e["type"] == "answer_delta"]
        assert deltas == ["## 一、整体匹配结论\n", "非常匹配该岗位，", "建议重点突出实习经历。"]
        # 确认第一个 answer_delta 在 verifier_node trace 之前就已经推送出来（真流式）
        first_delta_idx = next(i for i, e in enumerate(events) if e["type"] == "answer_delta")
        verifier_trace_idx = next(
            i for i, e in enumerate(events) if e["type"] == "trace" and e.get("agent") == "verifier_node"
        )
        assert first_delta_idx < verifier_trace_idx
    finally:
        orch.close()


def test_placeholder_resume_auto_loads_uploaded_kb_resume(tmp_path):
    """验证当工作区 resume_master.md 仍为示例模板时，自动读取资料库中上传的真实简历全部切块。"""
    orch, repo, _ = _make_orchestrator(
        tmp_path,
        resume_text="# 个人主简历模板（OfferPilot 示例，可替换为你的真实简历）\n示例内容\n",
    )
    try:
        doc = repo.save_knowledge_document(
            document_id="doc-resume-1",
            source_path=str(tmp_path / "侯同学-AI应用.pdf"),
            filename="侯同学-AI应用.pdf",
            content_hash="abc123",
            status="indexed",
            chunk_count=2,
        )
        repo.stage_document_chunks(
            doc.document_id,
            [
                {
                    "chunk_id": "c1",
                    "content_hash": "h1",
                    "content": "教育背景：某大学计算机科学与技术本科",
                    "vector_id": "v1",
                    "embedding_model": "test",
                    "chunk_order": 0,
                    "page": 1,
                    "source_path": doc.source_path,
                    "source_name": doc.filename,
                },
                {
                    "chunk_id": "c2",
                    "content_hash": "h2",
                    "content": "实习经历：虹软科技 AI 开发实习生，负责 RAGFlow 私有数据集对接",
                    "vector_id": "v2",
                    "embedding_model": "test",
                    "chunk_order": 1,
                    "page": 1,
                    "source_path": doc.source_path,
                    "source_name": doc.filename,
                },
            ],
        )
        repo.mark_chunks_indexed(["c1", "c2"])
        res = orch.tool_runtime.execute(
            "fs__read_workspace_file",
            {"relative_path": "resume_master.md"},
            user_id="candidate",
            user_role="admin",
            allow_write=False,
        )
        assert res.status == "done"
        assert "虹软科技" in res.output
        assert "教育背景" in res.output
        assert "个人主简历模板" not in res.output
    finally:
        orch.close()


def test_multi_turn_conversation_history_injected_into_fast_path_and_subgraph(tmp_path):
    """回归测试：多轮追问时，同会话前序对话（如上轮 JD 与已列问题）必须传入 Planner、Fast-Path 与 Subgraph。"""
    captured_calls: list[list[dict]] = []

    class _RecordingModel:
        def invoke(self, messages, **_kwargs):
            captured_calls.append(messages)
            system_prompt = str(messages[0].get("content", "")) if messages else ""
            if "输出 JSON" in system_prompt and "route_mode" in system_prompt:
                return _StubResponse(
                    '{"route_mode":"fast_path","skill_id":null,"reason":"追问","steps":["直接回答"]}'
                )
            return _StubResponse("结合上轮零售场景 JD，再补充 3 个零售业务集成相关深挖题。")

    orch, _, _ = _make_orchestrator(tmp_path, model=_RecordingModel())
    try:
        history = [
            {"role": "user", "content": "帮我分析零售场景 AI 应用工程师 JD：需打通商城、会员、营销后台"},
            {"role": "assistant", "content": "四、面试高频深挖问题：1. RAG 召回；2. Agent 编排"},
        ]
        events = list(
            orch.stream_run(
                "可能的问题这里再多想几个",
                user_id="candidate",
                user_role="admin",
                conversation_history=history,
            )
        )
        assert any(e["type"] == "answer_end" for e in events)
        # Planner 看到了历史上下文
        assert any("零售场景 AI 应用工程师" in str(m.get("content", "")) for m in captured_calls[0])
        # Fast-Path 执行器以完整多轮消息看到了上轮 JD 和已列问题
        fast_messages = captured_calls[1]
        assert any(m.get("role") == "user" and "商城、会员、营销后台" in str(m.get("content", "")) for m in fast_messages)
        assert any(m.get("role") == "assistant" and "面试高频深挖问题" in str(m.get("content", "")) for m in fast_messages)
    finally:
        orch.close()
