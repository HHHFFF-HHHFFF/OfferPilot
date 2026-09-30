"""验证 OfferPilot FastAPI 接口：认证、RBAC、MCP/Skills、投递看板、SSE 对话与 HITL 审批恢复。"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from agent.orchestrator import OfferPilotOrchestrator
from agent.tools.runtime import ToolRuntime
from api.app import create_app
from api.settings import ApiSettings
from auth.service import AuthService, AuthSettings
from storage.auth_repository import AuthRepository
from storage.conversation_repository import ConversationRepository
from storage.memory_repository import MemoryRepository
from storage.support_repository import SupportRepository


def _build_test_client(tmp_path):
    db = tmp_path / "api.db"
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "resume_master.md").write_text("# 主简历\nPython + LangGraph\n", encoding="utf-8")

    support_repo = SupportRepository(db)
    support_repo.upsert_user("candidate", "求职主账户", "AI 应用开发工程师")
    support_repo.upsert_user("demo", "演示只读账户", "AI 应用开发工程师")
    auth_repo = AuthRepository(db)
    conv_repo = ConversationRepository(db)
    mem_repo = MemoryRepository(db)

    settings = ApiSettings(
        jwt_secret="offerpilot-test-secret-key-at-least-32-chars",
        token_expire_seconds=3600,
        cors_origins=["http://127.0.0.1:5173"],
    )
    auth_service = AuthService(
        auth_repo,
        AuthSettings(jwt_secret=settings.jwt_secret, token_expire_seconds=3600),
    )
    auth_service.set_password("candidate", "StrongPass123", role="admin")
    auth_service.set_password("demo", "StrongPass123", role="member")

    runtime = ToolRuntime(support_repository=support_repo, memory_repository=mem_repo, workspace_root=str(ws))
    orchestrator = OfferPilotOrchestrator(
        support_repository=support_repo,
        memory_repository=mem_repo,
        tool_runtime=runtime,
        use_llm=False,
        checkpoint_db_path=":memory:",
    )

    class _DummySemanticMemory:
        def summarize(self, prev, msgs):
            return prev or "摘要"

        def extract_profile_facts(self, text):
            from memory.profile_extractor import extract_profile_facts

            return extract_profile_facts(text)

        def extract_weaknesses(self, text):
            from memory.profile_extractor import extract_weakness_candidates

            return extract_weakness_candidates(text)

    app = create_app(
        settings,
        support_repository=support_repo,
        auth_repository=auth_repo,
        conversation_repository=conv_repo,
        memory_repository=mem_repo,
        agent_factory=lambda: orchestrator,
        semantic_memory_service=_DummySemanticMemory(),
    )
    return TestClient(app), orchestrator, ws


def _login_headers(client: TestClient, user_id: str) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"user_id": user_id, "password": "StrongPass123"})
    assert resp.status_code == 200
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _parse_sse(text: str) -> list[dict]:
    events = []
    for block in text.strip().split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data:"):
                events.append(json.loads(line[5:].strip()))
    return events


def test_login_me_skills_mcp_and_applications_crud(tmp_path):
    client, orch, _ = _build_test_client(tmp_path)
    try:
        headers = _login_headers(client, "candidate")
        me = client.get("/api/v1/users/me", headers=headers)
        assert me.status_code == 200
        assert me.json()["role"] == "admin"

        skills = client.get("/api/v1/skills", headers=headers)
        assert skills.status_code == 200
        assert len(skills.json()) >= 3

        mcp_status = client.get("/api/v1/mcp/status", headers=headers)
        assert mcp_status.status_code == 200
        assert any(s["name"] == "career_context" for s in mcp_status.json())

        created = client.post(
            "/api/v1/applications",
            headers=headers,
            json={"company": "字节跳动", "role": "AI 应用开发工程师", "stage": "preparing"},
        )
        assert created.status_code == 201
        app_id = created.json()["application_id"]

        patched = client.patch(
            f"/api/v1/applications/{app_id}",
            headers=headers,
            json={"stage": "interview_1"},
        )
        assert patched.status_code == 200
        assert patched.json()["stage"] == "interview_1"

        deleted = client.delete(f"/api/v1/applications/{app_id}", headers=headers)
        assert deleted.status_code == 204
    finally:
        orch.close()


def test_stream_chat_hitl_approval_and_trace_endpoint(tmp_path):
    client, orch, ws = _build_test_client(tmp_path)
    try:
        headers = _login_headers(client, "candidate")
        resp = client.post(
            "/api/v1/chat/stream",
            headers=headers,
            json={"query": "结合我本地源码按字节 JD 改写简历并保存"},
        )
        assert resp.status_code == 200
        events = _parse_sse(resp.text)
        approval_evt = next(e for e in events if e["type"] == "approval_required")
        run_id = approval_evt["run_id"]
        target = approval_evt["approval"]["target_path"]
        assert not (ws / target).exists()

        # 审批恢复
        approve_resp = client.post(
            f"/api/v1/runs/{run_id}/approve",
            headers=headers,
            json={"decision": "approved"},
        )
        assert approve_resp.status_code == 200
        resumed_events = _parse_sse(approve_resp.text)
        assert any(e["type"] == "answer_end" for e in resumed_events)
        assert (ws / target).exists()

        # 查询 Trace
        trace_resp = client.get(f"/api/v1/runs/{run_id}/trace", headers=headers)
        assert trace_resp.status_code == 200
        assert trace_resp.json()["status"] == "completed"
    finally:
        orch.close()


def test_member_role_cannot_access_admin_knowledge_api(tmp_path):
    client, orch, _ = _build_test_client(tmp_path)
    try:
        demo_headers = _login_headers(client, "demo")
        resp = client.get("/api/v1/admin/knowledge/documents", headers=demo_headers)
        assert resp.status_code == 403
    finally:
        orch.close()
