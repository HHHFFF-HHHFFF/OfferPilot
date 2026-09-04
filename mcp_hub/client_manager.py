"""OfferPilot MCP Host / Client 管理器：支持 stdio 与 Streamable HTTP，负责命名空间隔离、发现与容错调用。"""

from __future__ import annotations

import asyncio
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from utils.config_handler import agent_config
from utils.logger_handler import logger
from utils.path_tool import get_abs_path


@dataclass(frozen=True)
class MCPServerConfig:
    name: str
    enabled: bool
    transport: str
    namespace: str
    description: str
    command: str = ""
    args: tuple[str, ...] = ()
    url: str = ""
    env: dict[str, str] = field(default_factory=dict)
    timeout_seconds: float = 15.0


@dataclass(frozen=True)
class DiscoveredMCPTool:
    namespaced_name: str
    server_name: str
    raw_name: str
    description: str
    input_schema: dict[str, Any]


@dataclass
class MCPServerStatus:
    name: str
    namespace: str
    transport: str
    description: str
    enabled: bool
    healthy: bool
    tools: list[str]
    last_error: str | None = None
    last_latency_ms: int | None = None


class MCPClientManager:
    """统一管理多个 MCP Server 的配置加载、动态工具发现（tools/list）与容错调用（tools/call）。"""

    def __init__(
        self,
        config_path: str | Path | None = None,
        *,
        db_path: str | Path | None = None,
        workspace_root: str | Path | None = None,
        project_root: str | Path | None = None,
    ):
        default_cfg = agent_config.get("mcp_config_path", "config/mcp_servers.yml")
        self.config_path = Path(config_path or get_abs_path(default_cfg))
        self.db_path = str(db_path or get_abs_path(agent_config.get("database_path", "data/offerpilot.db")))
        self.workspace_root = str(
            workspace_root or get_abs_path(agent_config.get("workspace_root", "data/workspace"))
        )
        self.project_root = str(project_root or get_abs_path("."))
        self.servers: dict[str, MCPServerConfig] = self._load_config()
        self._tool_cache: dict[str, DiscoveredMCPTool] = {}
        self._status_cache: dict[str, MCPServerStatus] = {
            name: MCPServerStatus(
                name=cfg.name,
                namespace=cfg.namespace,
                transport=cfg.transport,
                description=cfg.description,
                enabled=cfg.enabled,
                healthy=cfg.enabled,
                tools=[],
            )
            for name, cfg in self.servers.items()
        }

    def _load_config(self) -> dict[str, MCPServerConfig]:
        if not self.config_path.exists():
            return {}
        raw = yaml.safe_load(self.config_path.read_text(encoding="utf-8")) or {}
        servers: dict[str, MCPServerConfig] = {}
        for name, item in (raw.get("servers") or {}).items():
            command = str(item.get("command") or "")
            if command == "${PYTHON}":
                command = sys.executable
            servers[name] = MCPServerConfig(
                name=name,
                enabled=bool(item.get("enabled", True)),
                transport=str(item.get("transport", "stdio")),
                namespace=str(item.get("namespace", name)),
                description=str(item.get("description", "")),
                command=command,
                args=tuple(str(arg) for arg in (item.get("args") or [])),
                url=str(item.get("url") or ""),
                env={str(k): str(v) for k, v in (item.get("env") or {}).items()},
                timeout_seconds=float(item.get("timeout_seconds", 15.0)),
            )
        return servers

    def _build_stdio_params(self, cfg: MCPServerConfig) -> StdioServerParameters:
        env = dict(os.environ)
        env.update(
            {
                "OFFERPILOT_DB_PATH": self.db_path,
                "OFFERPILOT_WORKSPACE_ROOT": self.workspace_root,
                "OFFERPILOT_PROJECT_ROOT": self.project_root,
                "PYTHONIOENCODING": "utf-8",
            }
        )
        env.update(cfg.env)
        return StdioServerParameters(
            command=cfg.command,
            args=list(cfg.args),
            env=env,
            cwd=self.project_root,
        )

    async def _with_session(self, cfg: MCPServerConfig, action):
        if cfg.transport == "stdio":
            params = self._build_stdio_params(cfg)
            async with stdio_client(params) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    return await action(session)
        if cfg.transport == "streamable_http":
            from mcp.client.streamable_http import streamablehttp_client

            async with streamablehttp_client(cfg.url) as (read_stream, write_stream, _):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    return await action(session)
        raise ValueError(f"不支持的 MCP 传输协议：{cfg.transport}")

    async def discover_server_tools(self, server_name: str) -> list[DiscoveredMCPTool]:
        cfg = self.servers.get(server_name)
        if cfg is None or not cfg.enabled:
            return []
        started = time.perf_counter()
        try:
            tools_result = await asyncio.wait_for(
                self._with_session(cfg, lambda session: session.list_tools()),
                timeout=cfg.timeout_seconds,
            )
            discovered: list[DiscoveredMCPTool] = []
            for tool in getattr(tools_result, "tools", []):
                namespaced = f"{cfg.namespace}__{tool.name}"
                item = DiscoveredMCPTool(
                    namespaced_name=namespaced,
                    server_name=cfg.name,
                    raw_name=tool.name,
                    description=tool.description or "",
                    input_schema=getattr(tool, "inputSchema", None) or {"type": "object", "properties": {}},
                )
                self._tool_cache[namespaced] = item
                discovered.append(item)
            latency_ms = int((time.perf_counter() - started) * 1000)
            self._status_cache[server_name] = MCPServerStatus(
                name=cfg.name,
                namespace=cfg.namespace,
                transport=cfg.transport,
                description=cfg.description,
                enabled=cfg.enabled,
                healthy=True,
                tools=[item.namespaced_name for item in discovered],
                last_error=None,
                last_latency_ms=latency_ms,
            )
            return discovered
        except Exception as error:
            logger.warning("[MCP] Server %s 工具发现失败：%s", server_name, error)
            self._status_cache[server_name] = MCPServerStatus(
                name=cfg.name,
                namespace=cfg.namespace,
                transport=cfg.transport,
                description=cfg.description,
                enabled=cfg.enabled,
                healthy=False,
                tools=[],
                last_error=str(error),
            )
            return []

    async def discover_all_tools(self) -> list[DiscoveredMCPTool]:
        tasks = [
            self.discover_server_tools(name)
            for name, cfg in self.servers.items()
            if cfg.enabled
        ]
        results = await asyncio.gather(*tasks)
        return [tool for group in results for tool in group]

    async def call_tool(self, namespaced_name: str, arguments: dict[str, Any]) -> str:
        """通过标准 MCP JSON-RPC 协议调用指定命名空间下的工具。"""
        if "__" not in namespaced_name:
            raise ValueError(f"非法 MCP 工具名（缺少命名空间）：{namespaced_name}")
        namespace, raw_name = namespaced_name.split("__", 1)
        cfg = next(
            (item for item in self.servers.values() if item.namespace == namespace and item.enabled),
            None,
        )
        if cfg is None:
            raise KeyError(f"未找到命名空间 {namespace} 对应的已启用 MCP Server")

        started = time.perf_counter()
        try:
            result = await asyncio.wait_for(
                self._with_session(
                    cfg,
                    lambda session: session.call_tool(raw_name, arguments=arguments),
                ),
                timeout=cfg.timeout_seconds,
            )
            latency_ms = int((time.perf_counter() - started) * 1000)
            status = self._status_cache.get(cfg.name)
            if status is not None:
                status.healthy = True
                status.last_error = None
                status.last_latency_ms = latency_ms
            text_parts = [
                getattr(block, "text", str(block))
                for block in (getattr(result, "content", None) or [])
            ]
            return "\n".join(part for part in text_parts if part)
        except Exception as error:
            status = self._status_cache.get(cfg.name)
            if status is not None:
                status.healthy = False
                status.last_error = str(error)
            raise RuntimeError(f"MCP 工具 {namespaced_name} 调用失败：{error}") from error

    def call_tool_sync(self, namespaced_name: str, arguments: dict[str, Any]) -> str:
        """同步封装：兼容 LangGraph 同步节点调用。"""
        return asyncio.run(self.call_tool(namespaced_name, arguments))

    def list_server_statuses(self, *, probe: bool = False) -> list[dict[str, Any]]:
        if probe:
            try:
                asyncio.run(self.discover_all_tools())
            except RuntimeError:
                pass
        return [
            {
                "name": status.name,
                "namespace": status.namespace,
                "transport": status.transport,
                "description": status.description,
                "enabled": status.enabled,
                "healthy": status.healthy,
                "tools": list(status.tools),
                "last_error": status.last_error,
                "last_latency_ms": status.last_latency_ms,
            }
            for status in self._status_cache.values()
        ]
