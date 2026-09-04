"""验证双向 MCP Hub：真实 stdio 协议发现/调用、SSRF 防护与受限工作区安全策略。"""

from __future__ import annotations

import asyncio
import json

import pytest

from mcp_hub.client_manager import MCPClientManager
from mcp_hub import fetch_server, filesystem_server
from storage.support_repository import SupportRepository


def test_mcp_stdio_real_discovery_and_tool_call(tmp_path):
    db = tmp_path / "mcp.db"
    ws = tmp_path / "workspace"
    ws.mkdir()
    (ws / "resume_master.md").write_text("# 测试主简历\nLangGraph + MCP", encoding="utf-8")

    repo = SupportRepository(db)
    repo.upsert_user("candidate", "Tester")
    repo.create_application("candidate", company="字节跳动", role="AI 应用开发工程师")

    manager = MCPClientManager(db_path=db, workspace_root=ws)

    async def _run():
        tools = await manager.discover_all_tools()
        names = {tool.namespaced_name for tool in tools}
        assert "career__search_knowledge" in names
        assert "career__list_applications" in names
        assert "fs__read_workspace_file" in names
        assert "web__fetch_webpage" in names

        app_raw = await manager.call_tool("career__list_applications", {"user_id": "candidate"})
        parsed = json.loads(app_raw)
        assert parsed["applications"][0]["company"] == "字节跳动"

        fs_raw = await manager.call_tool(
            "fs__read_workspace_file", {"relative_path": "resume_master.md"}
        )
        assert "LangGraph + MCP" in fs_raw

    asyncio.run(_run())


def test_filesystem_mcp_blocks_traversal_and_master_overwrite(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFERPILOT_WORKSPACE_ROOT", str(tmp_path))
    with pytest.raises(PermissionError):
        filesystem_server.read_workspace_file("../secret.txt")
    with pytest.raises(PermissionError):
        filesystem_server.write_workspace_file("resume_master.md", "overwrite attempt")


def test_fetch_mcp_blocks_ssrf_private_and_loopback_urls():
    for bad_url in ("http://127.0.0.1:8000/health", "http://localhost/admin", "http://192.168.1.1"):
        with pytest.raises(PermissionError):
            fetch_server.fetch_webpage(bad_url)
