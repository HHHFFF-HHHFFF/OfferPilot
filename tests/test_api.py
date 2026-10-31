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

    class _StubGroundedModel:
        def invoke(self, messages, **_kwargs):
            system_prompt = str(messages[0].get("content", "")) if messages else ""
            if "输出 JSON" in system_prompt and "route_mode" in system_prompt:
                return type(
                    "_R",
                    (),
                    {
                        "content": (
                            '{"route_mode":"plan_execute","skill_id":"code_grounded_resume",'
                            '"reason":"简历改写","steps":["加载技能","并行拉数","改写评审","核验审批"]}'
                        )
                    },
                )()
            if "待核验内容" in str(messages[-1].get("content", "")):
                return type(
                    "_R",
                    (),
                    {"content": '{"passed": true, "feedback": "核验通过", "unsupported_claims": []}'},
                )()
            if "当前激活的 Skill SOP" in system_prompt:
                return type(
                    "_R",
                    (),
                    {
                        "content": (
                            "已基于主简历生成定向改写版本：\n\n"
                            "```markdown\n"
                            "# 主简历\n"
                            "Python + LangGraph 状态机编排与工具调用开发。\n"
                            "```\n"
                        )
                    },
                )()
            return type("_R", (), {"content": "保留主简历真实项目信息。"})()

    runtime = ToolRuntime(support_repository=support_repo, memory_repository=mem_repo, workspace_root=str(ws))
    orchestrator = OfferPilotOrchestrator(
        support_repository=support_repo,
        memory_repository=mem_repo,
        tool_runtime=runtime,
        model=_StubGroundedModel(),
        use_llm=True,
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


def test_project_harness_rename_and_cross_session_memory_evolve(tmp_path):
    """验证求职项目 CRUD、对话重命名/归类，以及同项目下跨会话 Project Memory Evolve 与跨项目隔离。"""
    client, orch, _ = _build_test_client(tmp_path)
    try:
        headers = _login_headers(client, "candidate")

        # 1. 创建两个独立求职项目并测试重命名
        p1 = client.post(
            "/api/v1/projects",
            headers=headers,
            json={"name": "零售 AI 岗", "company": "某零售集团", "role": "AI 应用工程师"},
        )
        assert p1.status_code == 201
        p1_id = p1.json()["project_id"]

        p1_renamed = client.patch(
            f"/api/v1/projects/{p1_id}",
            headers=headers,
            json={"name": "某零售集团 · AI 应用开发"},
        )
        assert p1_renamed.status_code == 200
        assert p1_renamed.json()["name"] == "某零售集团 · AI 应用开发"

        p2 = client.post(
            "/api/v1/projects",
            headers=headers,
            json={"name": "字节跳动 · Agent 岗", "company": "字节跳动", "role": "AI Agent"},
        )
        assert p2.status_code == 201
        p2_id = p2.json()["project_id"]

        # 2. 在项目 1 下创建会话 1，并测试重命名会话
        c1 = client.post(
            "/api/v1/conversations",
            headers=headers,
            json={"title": "初始会话", "project_id": p1_id},
        )
        assert c1.status_code == 201
        c1_id = c1.json()["conversation_id"]
        assert c1.json()["project_id"] == p1_id

        c1_renamed = client.patch(
            f"/api/v1/conversations/{c1_id}",
            headers=headers,
            json={"title": "一面复盘记录"},
        )
        assert c1_renamed.status_code == 200
        assert c1_renamed.json()["title"] == "一面复盘记录"

        # 3. 往项目 1 写入一条项目级演进记忆，并验证严格隔离（项目 2 不可见）
        m1 = client.post(
            f"/api/v1/projects/{p1_id}/memories",
            headers=headers,
            json={
                "topic": "目标岗位 JD 核心要求",
                "memory_key": "jd_core_requirements",
                "content": "需打通零售商城、会员与营销后台，考察 Python/Java + RAG + Agent 编排。",
            },
        )
        assert m1.status_code == 201
        assert m1.json()["version"] == 1

        # 同 key 再次写入应触发版本演进（version=2）而非重复堆砌
        m1_v2 = client.post(
            f"/api/v1/projects/{p1_id}/memories",
            headers=headers,
            json={
                "topic": "目标岗位 JD 核心要求",
                "memory_key": "jd_core_requirements",
                "content": "已补充二面重点：零售客服迁移方案 + Docker 容器化部署。",
            },
        )
        assert m1_v2.status_code == 201
        assert m1_v2.json()["version"] == 2

        p1_mems = client.get(f"/api/v1/projects/{p1_id}/memories", headers=headers).json()
        p2_mems = client.get(f"/api/v1/projects/{p2_id}/memories", headers=headers).json()
        assert len(p1_mems) == 1
        assert "零售客服迁移方案" in p1_mems[0]["content"]
        assert len(p2_mems) == 0

        # 4. 在项目 1 下发起新会话（会话 2）对话，验证能正常运行且删除项目不会误删会话
        chat_resp = client.post(
            "/api/v1/chat/stream",
            headers=headers,
            json={
                "query": "查一下我目前的投递进度",
                "project_id": p1_id,
            },
        )
        assert chat_resp.status_code == 200
        del_p1 = client.delete(f"/api/v1/projects/{p1_id}", headers=headers)
        assert del_p1.status_code == 204
        # 会话 1 仍保留并安全归入未归类（project_id=None）
        c1_after = client.get(f"/api/v1/conversations/{c1_id}", headers=headers)
        assert c1_after.status_code == 200
        assert c1_after.json()["conversation"]["project_id"] is None
    finally:
        orch.close()
