"""验证 LangGraph StateGraph 编排引擎：Fast-Path、Send 并行扇出、Subgraph、Checkpointer 与 HITL 审批恢复。"""

from __future__ import annotations

import pytest

from agent.orchestrator import OfferPilotOrchestrator
from agent.tools.runtime import ToolRuntime
from storage.memory_repository import MemoryRepository
from storage.support_repository import SupportRepository


def _make_orchestrator(tmp_path):
    db = tmp_path / "offerpilot.db"
    ws = tmp_path / "workspace"
    ws.mkdir()
    (ws / "resume_master.md").write_text("# 个人主简历\n熟悉 Python 与 LangGraph\n", encoding="utf-8")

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
        use_llm=False,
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
    orch, repo, ws = _make_orchestrator(tmp_path)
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
        target_path = approval_event["approval"]["target_path"]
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
    orch, _, ws = _make_orchestrator(tmp_path)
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
