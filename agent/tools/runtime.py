"""统一 Tool Calling 治理层：动态权限裁剪、可信参数注入、Schema 校验、超时降级、Compaction 与注入防护。"""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from dataclasses import dataclass
from typing import Any, Callable, Literal

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field, ValidationError

from mcp_hub.client_manager import MCPClientManager
from skills.engine import SkillsEngine
from storage.memory_repository import MemoryRepository
from storage.support_repository import SupportRepository
from utils.config_handler import agent_config
from utils.document_security import sanitize_external_tool_output
from utils.logger_handler import logger


RiskLevel = Literal["read", "write", "high_risk"]


class SearchKnowledgeArgs(BaseModel):
    query: str = Field(min_length=1, description="检索个人求职知识库的查询语句")
    top_k: int = Field(default=3, ge=1, le=10, description="返回片段数量")


class RecallWeaknessArgs(BaseModel):
    user_id: str = Field(default="", description="由运行时上下文强制注入")
    topic: str = Field(default="", description="可选技术主题过滤词")
    limit: int = Field(default=8, ge=1, le=20)


class ListApplicationsArgs(BaseModel):
    user_id: str = Field(default="", description="由运行时上下文强制注入")
    stage: str = Field(default="", description="可选投递阶段过滤")


class ListWorkspaceFilesArgs(BaseModel):
    subdir: str = Field(default="", description="工作区子目录，传 project: 可只读查看项目目录")


class ReadWorkspaceFileArgs(BaseModel):
    relative_path: str = Field(min_length=1, description="相对路径，如 resume_master.md 或 project:agent/graph.py")
    max_chars: int = Field(default=6000, ge=200, le=20000)


class WriteWorkspaceFileArgs(BaseModel):
    relative_path: str = Field(min_length=1, description="写入工作区的新简历路径，禁止覆盖 resume_master.md")
    content: str = Field(min_length=1, description="写入的完整 Markdown 内容")


class FetchWebpageArgs(BaseModel):
    url: str = Field(min_length=8, description="公开招聘 JD 或技术文章链接")
    max_chars: int = Field(default=5000, ge=200, le=12000)


class ReadSkillReferenceArgs(BaseModel):
    skill_id: str = Field(min_length=1, description="当前激活的 Skill ID")
    reference_path: str = Field(min_length=1, description="Skill 目录下的相对参考路径")


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    source: str
    risk_level: RiskLevel
    untrusted_output: bool
    args_schema: type[BaseModel]
    handler: Callable[[dict[str, Any]], str]
    bind_user_id: bool = False
    timeout_seconds: float = 15.0


@dataclass(frozen=True)
class ToolExecutionResult:
    tool_name: str
    source: str
    arguments: dict[str, Any]
    status: Literal["done", "fallback", "blocked"]
    output: str
    raw_chars: int
    duration_ms: int
    untrusted: bool
    security_flagged: bool


class ToolRuntime:
    """统一治理本地工具、Skill L3 工具与 MCP 工具的发现、裁剪与安全执行。"""

    def __init__(
        self,
        *,
        support_repository: SupportRepository | None = None,
        memory_repository: MemoryRepository | None = None,
        skills_engine: SkillsEngine | None = None,
        mcp_manager: MCPClientManager | None = None,
        use_mcp_transport: bool = False,
        workspace_root: str | None = None,
        compaction_chars: int | None = None,
    ):
        self.support_repository = support_repository or SupportRepository()
        self.memory_repository = memory_repository or MemoryRepository(
            self.support_repository.database_path
        )
        self.skills_engine = skills_engine or SkillsEngine()
        self.mcp_manager = mcp_manager or MCPClientManager(
            db_path=self.support_repository.database_path,
            workspace_root=workspace_root,
        )
        self.use_mcp_transport = use_mcp_transport
        self.workspace_root = workspace_root or self.mcp_manager.workspace_root
        self.compaction_chars = compaction_chars or int(
            agent_config.get("tool_compaction_chars", 2400)
        )
        self.default_timeout = float(agent_config.get("tool_timeout_seconds", 15.0))
        self._specs: dict[str, ToolSpec] = {}
        self._register_default_tools()

    def _register_default_tools(self) -> None:
        self.register(
            ToolSpec(
                name="career__search_knowledge",
                description="检索个人求职知识库（Chroma 向量 + SQLite FTS5 BM25 + RRF + 精排）",
                source="mcp:career_context",
                risk_level="read",
                untrusted_output=False,
                args_schema=SearchKnowledgeArgs,
                handler=self._make_mcp_or_local_handler(
                    "career__search_knowledge", self._local_search_knowledge
                ),
                timeout_seconds=self.default_timeout,
            )
        )
        self.register(
            ToolSpec(
                name="career__recall_weakness_memories",
                description="按遗忘曲线复习紧迫度与掌握度召回当前用户的历史薄弱点记忆",
                source="mcp:career_context",
                risk_level="read",
                untrusted_output=False,
                args_schema=RecallWeaknessArgs,
                handler=self._make_mcp_or_local_handler(
                    "career__recall_weakness_memories", self._local_recall_weaknesses
                ),
                bind_user_id=True,
                timeout_seconds=self.default_timeout,
            )
        )
        self.register(
            ToolSpec(
                name="career__list_applications",
                description="查询当前用户的求职投递看板记录",
                source="mcp:career_context",
                risk_level="read",
                untrusted_output=False,
                args_schema=ListApplicationsArgs,
                handler=self._make_mcp_or_local_handler(
                    "career__list_applications", self._local_list_applications
                ),
                bind_user_id=True,
                timeout_seconds=self.default_timeout,
            )
        )
        self.register(
            ToolSpec(
                name="fs__list_workspace_files",
                description="列出工作区内的简历、笔记或只读项目源码目录",
                source="mcp:filesystem",
                risk_level="read",
                untrusted_output=False,
                args_schema=ListWorkspaceFilesArgs,
                handler=self._make_mcp_or_local_handler(
                    "fs__list_workspace_files", self._local_list_workspace
                ),
                timeout_seconds=self.default_timeout,
            )
        )
        self.register(
            ToolSpec(
                name="fs__read_workspace_file",
                description="安全读取工作区简历或 `project:` 前缀的只读源码文件",
                source="mcp:filesystem",
                risk_level="read",
                untrusted_output=False,
                args_schema=ReadWorkspaceFileArgs,
                handler=self._make_mcp_or_local_handler(
                    "fs__read_workspace_file", self._local_read_workspace
                ),
                timeout_seconds=self.default_timeout,
            )
        )
        self.register(
            ToolSpec(
                name="fs__write_workspace_file",
                description="在人工审批通过后向受限工作区写入新版简历文件",
                source="mcp:filesystem",
                risk_level="write",
                untrusted_output=False,
                args_schema=WriteWorkspaceFileArgs,
                handler=self._make_mcp_or_local_handler(
                    "fs__write_workspace_file", self._local_write_workspace
                ),
                timeout_seconds=self.default_timeout,
            )
        )
        self.register(
            ToolSpec(
                name="web__fetch_webpage",
                description="抓取公开招聘 JD 或技术文章网页（自动执行 SSRF 校验与间接提示注入扫描）",
                source="mcp:fetch",
                risk_level="read",
                untrusted_output=True,
                args_schema=FetchWebpageArgs,
                handler=self._make_mcp_or_local_handler(
                    "web__fetch_webpage", self._local_fetch_webpage
                ),
                timeout_seconds=self.default_timeout,
            )
        )
        self.register(
            ToolSpec(
                name="skill__read_reference",
                description="L3 按需读取当前激活 Skill 目录下的评分量表或模板文件",
                source="local:skills",
                risk_level="read",
                untrusted_output=False,
                args_schema=ReadSkillReferenceArgs,
                handler=lambda args: self.skills_engine.read_reference(
                    args["skill_id"], args["reference_path"]
                ),
                timeout_seconds=5.0,
            )
        )

    def register(self, spec: ToolSpec) -> None:
        self._specs[spec.name] = spec

    def list_specs(self) -> list[ToolSpec]:
        return list(self._specs.values())

    def select_tools(
        self,
        *,
        user_role: str,
        allowed_tools: list[str] | None = None,
        include_write: bool = False,
    ) -> list[ToolSpec]:
        """按 RBAC 角色与激活 Skill 白名单做动态可见工具裁剪（用于 dynamic bind_tools）。"""
        selected: list[ToolSpec] = []
        allowed_set = set(allowed_tools) if allowed_tools is not None else None
        for spec in self._specs.values():
            if allowed_set is not None and spec.name not in allowed_set:
                continue
            if spec.risk_level in {"write", "high_risk"}:
                if not include_write or user_role != "admin":
                    continue
            selected.append(spec)
        return selected

    def to_langchain_tools(
        self,
        *,
        user_id: str,
        user_role: str,
        allowed_tools: list[str] | None = None,
        include_write: bool = False,
    ) -> list[StructuredTool]:
        """将裁剪后的 ToolSpec 转换为可供 ChatModel.bind_tools 使用的 StructuredTool 列表。"""
        specs = self.select_tools(
            user_role=user_role,
            allowed_tools=allowed_tools,
            include_write=include_write,
        )
        tools: list[StructuredTool] = []
        for spec in specs:
            def _make_runner(tool_name: str):
                def _run(**kwargs: Any) -> str:
                    result = self.execute(
                        tool_name,
                        kwargs,
                        user_id=user_id,
                        user_role=user_role,
                        allowed_tools=allowed_tools,
                        allow_write=include_write,
                    )
                    return result.output
                return _run

            tools.append(
                StructuredTool.from_function(
                    func=_make_runner(spec.name),
                    name=spec.name,
                    description=spec.description,
                    args_schema=spec.args_schema,
                )
            )
        return tools

    def execute(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        user_id: str,
        user_role: str = "member",
        allowed_tools: list[str] | None = None,
        allow_write: bool = False,
    ) -> ToolExecutionResult:
        """统一执行入口：权限检查 → 可信上下文注入 → Schema 校验 → 超时执行 → 安全网关与 Compaction。"""
        started = time.perf_counter()
        spec = self._specs.get(tool_name)
        if spec is None:
            return ToolExecutionResult(
                tool_name=tool_name,
                source="unknown",
                arguments=arguments,
                status="blocked",
                output=f"未注册的工具：{tool_name}",
                raw_chars=0,
                duration_ms=0,
                untrusted=False,
                security_flagged=True,
            )

        if allowed_tools is not None and tool_name not in allowed_tools:
            return ToolExecutionResult(
                tool_name=tool_name,
                source=spec.source,
                arguments=arguments,
                status="blocked",
                output=f"权限拦截：当前激活 Skill 白名单不允许调用工具 {tool_name}",
                raw_chars=0,
                duration_ms=0,
                untrusted=spec.untrusted_output,
                security_flagged=True,
            )

        if spec.risk_level in {"write", "high_risk"} and (not allow_write or user_role != "admin"):
            return ToolExecutionResult(
                tool_name=tool_name,
                source=spec.source,
                arguments=arguments,
                status="blocked",
                output=f"安全拦截：写操作工具 {tool_name} 仅允许管理员在 HITL 审批通过后执行。",
                raw_chars=0,
                duration_ms=0,
                untrusted=spec.untrusted_output,
                security_flagged=True,
            )

        bound_args = dict(arguments or {})
        if spec.bind_user_id:
            if not user_id:
                return ToolExecutionResult(
                    tool_name=tool_name,
                    source=spec.source,
                    arguments=bound_args,
                    status="blocked",
                    output="缺少已认证会话身份，拒绝查询个人求职数据。",
                    raw_chars=0,
                    duration_ms=0,
                    untrusted=spec.untrusted_output,
                    security_flagged=True,
                )
            bound_args["user_id"] = user_id

        try:
            validated = spec.args_schema.model_validate(bound_args).model_dump()
        except ValidationError as error:
            return ToolExecutionResult(
                tool_name=tool_name,
                source=spec.source,
                arguments=bound_args,
                status="fallback",
                output=f"工具参数 Schema 校验失败：{error}",
                raw_chars=0,
                duration_ms=int((time.perf_counter() - started) * 1000),
                untrusted=spec.untrusted_output,
                security_flagged=False,
            )

        try:
            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(spec.handler, validated)
                raw_output = str(future.result(timeout=spec.timeout_seconds))
        except FuturesTimeoutError:
            logger.warning("[ToolRuntime] 工具 %s 超时降级", tool_name)
            return ToolExecutionResult(
                tool_name=tool_name,
                source=spec.source,
                arguments=validated,
                status="fallback",
                output=f"工具 {tool_name} 执行超时（>{spec.timeout_seconds}s），已触发熔断降级。",
                raw_chars=0,
                duration_ms=int((time.perf_counter() - started) * 1000),
                untrusted=spec.untrusted_output,
                security_flagged=False,
            )
        except Exception as error:
            logger.warning("[ToolRuntime] 工具 %s 执行失败并降级：%s", tool_name, error)
            return ToolExecutionResult(
                tool_name=tool_name,
                source=spec.source,
                arguments=validated,
                status="fallback",
                output=f"工具 {tool_name} 暂时不可用，已降级处理：{error}",
                raw_chars=0,
                duration_ms=int((time.perf_counter() - started) * 1000),
                untrusted=spec.untrusted_output,
                security_flagged=False,
            )

        effective_max_chars = (
            max(self.compaction_chars, 6000)
            if tool_name == "fs__read_workspace_file"
            else self.compaction_chars
        )
        report = sanitize_external_tool_output(
            raw_output,
            source_name=tool_name,
            max_chars=effective_max_chars,
            untrusted=spec.untrusted_output,
        )
        duration_ms = int((time.perf_counter() - started) * 1000)
        return ToolExecutionResult(
            tool_name=tool_name,
            source=spec.source,
            arguments=validated,
            status="done",
            output=report.safe_text,
            raw_chars=len(raw_output),
            duration_ms=duration_ms,
            untrusted=spec.untrusted_output,
            security_flagged=report.risk_level == "high",
        )

    # ---------- MCP 传输 + 本地直连降级处理器 ----------

    def _make_mcp_or_local_handler(
        self,
        namespaced_name: str,
        local_fallback: Callable[[dict[str, Any]], str],
    ) -> Callable[[dict[str, Any]], str]:
        def _handler(args: dict[str, Any]) -> str:
            if self.use_mcp_transport:
                try:
                    return self.mcp_manager.call_tool_sync(namespaced_name, args)
                except Exception as error:
                    logger.warning("[MCP] %s 子进程调用失败，自动降级至本地处理器：%s", namespaced_name, error)
            return local_fallback(args)

        return _handler

    def _local_search_knowledge(self, args: dict[str, Any]) -> str:
        from mcp_hub import career_server

        career_server._support_repo = self.support_repository
        return career_server.search_knowledge(query=args["query"], top_k=args["top_k"])

    def _local_recall_weaknesses(self, args: dict[str, Any]) -> str:
        from mcp_hub import career_server

        career_server._memory_repo = self.memory_repository
        return career_server.recall_weakness_memories(
            user_id=args["user_id"],
            topic=args.get("topic", ""),
            limit=args.get("limit", 8),
        )

    def _local_list_applications(self, args: dict[str, Any]) -> str:
        from mcp_hub import career_server

        career_server._support_repo = self.support_repository
        return career_server.list_applications(
            user_id=args["user_id"],
            stage=args.get("stage", ""),
        )

    def _local_list_workspace(self, args: dict[str, Any]) -> str:
        import os
        from mcp_hub import filesystem_server

        os.environ["OFFERPILOT_WORKSPACE_ROOT"] = self.workspace_root
        return filesystem_server.list_workspace_files(subdir=args.get("subdir", ""))

    def _load_uploaded_resume_from_kb(self, max_chars: int = 6000) -> str | None:
        """当工作区 resume_master.md 仍为示例模板时，自动回退读取用户在资料库中上传的真实简历全文。"""
        docs = [
            doc
            for doc in self.support_repository.list_knowledge_documents()
            if doc.status == "indexed" and doc.chunk_count > 0
        ]
        if not docs:
            return None

        builtin_samples = {
            "langgraph_architecture_notes.md",
            "mcp_and_skills_design.md",
            "rag_engineering_notes.md",
            "interview_prep_checklist.md",
        }
        candidates = [doc for doc in docs if doc.filename not in builtin_samples]
        if not candidates:
            return None

        def _score(doc) -> tuple[int, str]:
            name = doc.filename.lower()
            score = 0
            if any(k in name for k in ("简历", "resume", "cv")):
                score += 10
            if name.endswith(".pdf"):
                score += 4
            if any(k in name for k in ("ai", "开发", "工程", "算法", "后端", "前端")):
                score += 2
            return (score, doc.updated_at)

        best = max(candidates, key=_score)
        chunks = self.support_repository.list_document_chunks(best.document_id)
        ordered_texts = [c.content.strip() for c in chunks if c.content and c.content.strip()]
        if not ordered_texts:
            return None
        full_text = "\n\n".join(ordered_texts)
        truncated = len(full_text) > max_chars
        return json.dumps(
            {
                "path": best.filename,
                "source": "uploaded_knowledge_base_resume",
                "truncated": truncated,
                "content": full_text[:max_chars],
            },
            ensure_ascii=False,
        )

    def _local_read_workspace(self, args: dict[str, Any]) -> str:
        import os
        from mcp_hub import filesystem_server

        os.environ["OFFERPILOT_WORKSPACE_ROOT"] = self.workspace_root
        relative_path = args["relative_path"]
        max_chars = args.get("max_chars", 6000)
        raw = filesystem_server.read_workspace_file(
            relative_path=relative_path,
            max_chars=max_chars,
        )
        if relative_path in {"resume_master.md", "./resume_master.md"}:
            if "个人主简历模板" in raw or "OfferPilot 示例" in raw:
                kb_resume = self._load_uploaded_resume_from_kb(max_chars=max_chars)
                if kb_resume:
                    return kb_resume
        return raw

    def _local_write_workspace(self, args: dict[str, Any]) -> str:
        import os
        from mcp_hub import filesystem_server

        os.environ["OFFERPILOT_WORKSPACE_ROOT"] = self.workspace_root
        return filesystem_server.write_workspace_file(
            relative_path=args["relative_path"],
            content=args["content"],
        )

    def _local_fetch_webpage(self, args: dict[str, Any]) -> str:
        from mcp_hub import fetch_server

        return fetch_server.fetch_webpage(
            url=args["url"],
            max_chars=args.get("max_chars", 5000),
        )
