"""创建 OfferPilot FastAPI 应用并连接认证、仓储、LangGraph 编排器与 MCP/Skills 面板。"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import threading
from collections.abc import Callable, Iterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from agent.orchestrator import OfferPilotOrchestrator
from api.schemas import (
    ApplicationCreateRequest,
    ApplicationResponse,
    ApplicationUpdateRequest,
    ApprovalDecisionRequest,
    ChatRequest,
    ConnectionTestRequest,
    ConnectionTestResponse,
    ConversationDetailResponse,
    ConversationMessageResponse,
    ConversationSummaryResponse,
    CreateConversationRequest,
    CurrentUserResponse,
    KnowledgeChunkResponse,
    KnowledgeDocumentResponse,
    KnowledgeUploadRequest,
    LoginRequest,
    MCPServerStatusResponse,
    MemoryItemResponse,
    MemoryUpdateRequest,
    ProjectCreateRequest,
    ProjectMemoryCreateRequest,
    ProjectResponse,
    ProjectUpdateRequest,
    RunTraceResponse,
    RuntimeSettingsResponse,
    RuntimeSettingsUpdateRequest,
    SkillSummaryResponse,
    TokenResponse,
    UpdateConversationRequest,
    UpdateProfileRequest,
)
from api.settings import ApiSettings
from auth.service import AuthService, AuthSettings, AuthenticationError
from auth.tokens import TokenError
from mcp_hub.client_manager import MCPClientManager
from memory.project_memory_evolver import evolve_project_memory
from memory.semantic_memory import SemanticMemoryService
from skills.engine import SkillsEngine
from storage.auth_repository import AuthRepository
from storage.conversation_repository import ConversationRepository
from storage.memory_repository import MemoryRepository, WorkingMemory
from storage.support_repository import CareerUser, SupportRepository
from utils.logger_handler import logger


@dataclass(frozen=True)
class CurrentIdentity:
    user: CareerUser
    role: str


class LazyProvider:
    """线程安全懒加载容器，避免健康检查和登录接口提前初始化模型或向量库。"""

    def __init__(self, factory: Callable[[], Any]):
        self.factory = factory
        self._instance: Any | None = None
        self._lock = threading.Lock()

    def get(self) -> Any:
        if self._instance is None:
            with self._lock:
                if self._instance is None:
                    self._instance = self.factory()
        return self._instance


def create_app(
    settings: ApiSettings,
    *,
    support_repository: SupportRepository | None = None,
    auth_repository: AuthRepository | None = None,
    conversation_repository: ConversationRepository | None = None,
    memory_repository: MemoryRepository | None = None,
    skills_engine: SkillsEngine | None = None,
    mcp_manager: MCPClientManager | None = None,
    agent_factory: Callable[[], Any] | None = None,
    knowledge_service_factory: Callable[[], Any] | None = None,
    semantic_memory_service: Any | None = None,
) -> FastAPI:
    support_repository = support_repository or SupportRepository()
    auth_repository = auth_repository or AuthRepository(support_repository.database_path)
    conversation_repository = conversation_repository or ConversationRepository(
        support_repository.database_path
    )
    memory_repository = memory_repository or MemoryRepository(
        support_repository.database_path
    )
    skills_engine = skills_engine or SkillsEngine()
    mcp_manager = mcp_manager or MCPClientManager(db_path=support_repository.database_path)
    semantic_memory_service = semantic_memory_service or SemanticMemoryService()
    auth_service = AuthService(
        auth_repository,
        AuthSettings(
            jwt_secret=settings.jwt_secret,
            token_expire_seconds=settings.token_expire_seconds,
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
        ),
    )
    if agent_factory is None:
        def agent_factory():
            return OfferPilotOrchestrator(
                support_repository=support_repository,
                memory_repository=memory_repository,
                skills_engine=skills_engine,
                mcp_manager=mcp_manager,
            )
    agent_provider = LazyProvider(agent_factory)

    if knowledge_service_factory is None:
        def knowledge_service_factory():
            from rag.knowledge_service import KnowledgeBaseService
            from rag.vector_store import VectorStoreService

            return KnowledgeBaseService(VectorStoreService(support_repository), support_repository)
    knowledge_service_provider = LazyProvider(knowledge_service_factory)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        role_hints = support_repository.seed_business_data()
        memory_repository.compact_memories()
        if settings.demo_password:
            for user in support_repository.list_users():
                if auth_repository.get_credential(user.user_id) is None:
                    auth_service.set_password(
                        user.user_id,
                        settings.demo_password,
                        role=role_hints.get(user.user_id, "member"),
                    )

        async def maintain_memories() -> None:
            while True:
                await asyncio.sleep(6 * 60 * 60)
                memory_repository.compact_memories()

        maintenance_task = asyncio.create_task(maintain_memories())
        try:
            yield
        finally:
            maintenance_task.cancel()
            with suppress(asyncio.CancelledError):
                await maintenance_task

    app = FastAPI(
        title="OfferPilot 多智能体求职编排平台 API",
        version="2.0.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
    bearer = HTTPBearer(auto_error=False)

    def current_identity(
        credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    ) -> CurrentIdentity:
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="缺少访问令牌",
                headers={"WWW-Authenticate": "Bearer"},
            )
        try:
            claims = auth_service.verify_token(credentials.credentials)
        except TokenError as error:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=str(error),
                headers={"WWW-Authenticate": "Bearer"},
            ) from error

        credential = auth_repository.get_credential(claims.user_id)
        user = support_repository.get_user(claims.user_id)
        if credential is None or not credential.is_active or user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="当前账户不可用",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return CurrentIdentity(user=user, role=credential.role)

    def admin_identity(
        identity: CurrentIdentity = Depends(current_identity),
    ) -> CurrentIdentity:
        if identity.role != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="仅管理员可以访问知识库运营与写操作功能",
            )
        return identity

    def serialize_knowledge_document(document: Any) -> KnowledgeDocumentResponse:
        return KnowledgeDocumentResponse(
            document_id=document.document_id,
            filename=document.filename,
            status=document.status,
            chunk_count=document.chunk_count,
            risk_level=document.risk_level,
            failure_reason=document.failure_reason,
            category=getattr(document, "category", "general"),
            created_at=document.created_at,
            updated_at=document.updated_at,
        )

    def serialize_memory(memory: Any) -> MemoryItemResponse:
        return MemoryItemResponse(
            memory_id=memory.memory_id,
            scope_key=memory.scope_key,
            conversation_id=memory.conversation_id,
            memory_type=memory.memory_type,
            memory_key=memory.memory_key,
            agent_name=memory.agent_name,
            skill_id=memory.skill_id,
            topic=memory.topic,
            company_tag=memory.company_tag,
            mastery_level=memory.mastery_level,
            next_review_at=memory.next_review_at,
            content=memory.content,
            confidence=memory.confidence,
            version=memory.version,
            created_at=memory.created_at,
            updated_at=memory.updated_at,
            expires_at=memory.expires_at,
        )

    def encode_sse(event: dict[str, Any]) -> str:
        return (
            f"event: {event.get('type', 'message')}\n"
            f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "offerpilot"}

    @app.post("/api/v1/auth/login", response_model=TokenResponse)
    def login(payload: LoginRequest) -> TokenResponse:
        try:
            token, expires_in = auth_service.login(payload.user_id, payload.password)
        except AuthenticationError as error:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=str(error),
            ) from error
        return TokenResponse(access_token=token, expires_in=expires_in)

    @app.get("/api/v1/users/me", response_model=CurrentUserResponse)
    def get_current_user(identity: CurrentIdentity = Depends(current_identity)):
        return CurrentUserResponse(
            user_id=identity.user.user_id,
            display_name=identity.user.display_name,
            target_role=identity.user.target_role,
            role=identity.role,
        )

    @app.patch("/api/v1/users/me", response_model=CurrentUserResponse)
    def update_current_user(
        payload: UpdateProfileRequest,
        identity: CurrentIdentity = Depends(current_identity),
    ):
        updated = support_repository.upsert_user(
            identity.user.user_id,
            display_name=(payload.display_name or identity.user.display_name).strip(),
            target_role=(payload.target_role or identity.user.target_role).strip(),
        )
        return CurrentUserResponse(
            user_id=updated.user_id,
            display_name=updated.display_name,
            target_role=updated.target_role,
            role=identity.role,
        )

    def _serialize_runtime_settings() -> RuntimeSettingsResponse:
        from model.factory import get_effective_runtime_config

        cfg = get_effective_runtime_config()
        api_key = cfg["api_key"]
        masked = f"{api_key[:6]}...{api_key[-4:]}" if len(api_key) >= 12 else ("已配置" if api_key else "")
        return RuntimeSettingsResponse(
            base_url=cfg["base_url"],
            chat_model_name=cfg["chat_model_name"],
            embedding_model_name=cfg["embedding_model_name"],
            api_protocol=cfg["api_protocol"],
            request_timeout_seconds=cfg["request_timeout_seconds"],
            enable_vision=cfg["enable_vision"],
            has_api_key=bool(api_key),
            api_key_masked=masked,
            workspace_root=mcp_manager.workspace_root,
        )

    @app.get("/api/v1/settings/runtime", response_model=RuntimeSettingsResponse)
    def get_runtime_settings(_: CurrentIdentity = Depends(current_identity)):
        return _serialize_runtime_settings()

    @app.patch("/api/v1/settings/runtime", response_model=RuntimeSettingsResponse)
    def update_runtime_settings(
        payload: RuntimeSettingsUpdateRequest,
        _: CurrentIdentity = Depends(admin_identity),
    ):
        from model.factory import save_local_runtime_settings

        updates: dict[str, Any] = {}
        if payload.base_url is not None:
            updates["base_url"] = payload.base_url
        if payload.chat_model_name is not None:
            updates["chat_model_name"] = payload.chat_model_name
        if payload.api_key is not None and payload.api_key.strip():
            updates["api_key"] = payload.api_key.strip()
        if payload.api_protocol is not None:
            updates["api_protocol"] = payload.api_protocol
        if payload.request_timeout_seconds is not None:
            updates["request_timeout_seconds"] = payload.request_timeout_seconds
        if payload.enable_vision is not None:
            updates["enable_vision"] = payload.enable_vision
        if updates:
            save_local_runtime_settings(updates)
        return _serialize_runtime_settings()

    @app.post("/api/v1/settings/test-connection", response_model=ConnectionTestResponse)
    def test_runtime_connection(
        payload: ConnectionTestRequest,
        _: CurrentIdentity = Depends(admin_identity),
    ):
        from model.factory import test_llm_connection

        result = test_llm_connection(
            base_url=payload.base_url,
            api_key=payload.api_key,
            chat_model_name=payload.chat_model_name,
            api_protocol=payload.api_protocol,
            request_timeout_seconds=payload.request_timeout_seconds,
        )
        return ConnectionTestResponse(
            ok=result.ok,
            latency_ms=result.latency_ms,
            protocol=result.protocol,
            model=result.model,
            message=result.message,
            preview=result.preview,
        )

    # ---------- MCP & Skills 状态可观测接口 ----------

    @app.get("/api/v1/skills", response_model=list[SkillSummaryResponse])
    def list_skills(_: CurrentIdentity = Depends(current_identity)):
        return [
            SkillSummaryResponse(
                skill_id=skill.skill_id,
                name=skill.name,
                description=skill.description,
                allowed_tools=list(skill.allowed_tools),
                required_mcp=list(skill.required_mcp),
                risk_level=skill.risk_level,
                references=list(skill.references),
            )
            for skill in skills_engine.list_skills()
        ]

    @app.get("/api/v1/mcp/status", response_model=list[MCPServerStatusResponse])
    def get_mcp_status(
        probe: bool = Query(default=False, description="是否主动通过 stdio 探测所有 MCP Server 工具列表"),
        _: CurrentIdentity = Depends(current_identity),
    ):
        return [
            MCPServerStatusResponse(**item)
            for item in mcp_manager.list_server_statuses(probe=probe)
        ]

    @app.get("/api/v1/runs/{run_id}/trace", response_model=RunTraceResponse)
    def get_run_trace(
        run_id: str,
        identity: CurrentIdentity = Depends(current_identity),
    ):
        trace = support_repository.get_run_trace(identity.user.user_id, run_id)
        if trace is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="运行 Trace 不存在")
        return RunTraceResponse(**trace.__dict__)

    # ---------- 求职投递看板 CRUD ----------

    @app.get("/api/v1/applications", response_model=list[ApplicationResponse])
    def list_applications(
        stage: str | None = Query(default=None),
        identity: CurrentIdentity = Depends(current_identity),
    ):
        return [
            ApplicationResponse(**item.__dict__)
            for item in support_repository.list_applications(identity.user.user_id, stage=stage)
        ]

    @app.post(
        "/api/v1/applications",
        response_model=ApplicationResponse,
        status_code=status.HTTP_201_CREATED,
    )
    def create_application(
        payload: ApplicationCreateRequest,
        identity: CurrentIdentity = Depends(current_identity),
    ):
        created = support_repository.create_application(
            identity.user.user_id,
            company=payload.company,
            role=payload.role,
            jd_url=payload.jd_url,
            jd_summary=payload.jd_summary,
            stage=payload.stage,
        )
        return ApplicationResponse(**created.__dict__)

    @app.patch("/api/v1/applications/{application_id}", response_model=ApplicationResponse)
    def update_application(
        application_id: str,
        payload: ApplicationUpdateRequest,
        identity: CurrentIdentity = Depends(current_identity),
    ):
        updated = support_repository.update_application(
            identity.user.user_id,
            application_id,
            stage=payload.stage,
            jd_summary=payload.jd_summary,
            resume_version_id=payload.resume_version_id,
        )
        if updated is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="投递记录不存在")
        return ApplicationResponse(**updated.__dict__)

    @app.delete("/api/v1/applications/{application_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_application(
        application_id: str,
        identity: CurrentIdentity = Depends(current_identity),
    ) -> None:
        if not support_repository.delete_application(identity.user.user_id, application_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="投递记录不存在")

    # ---------- 记忆与薄弱点管理 ----------

    @app.get("/api/v1/memories", response_model=list[MemoryItemResponse])
    def list_memories(identity: CurrentIdentity = Depends(current_identity)):
        return [
            serialize_memory(memory)
            for memory in memory_repository.list_active_memories(
                identity.user.user_id,
                limit=100,
            )
        ]

    @app.patch("/api/v1/memories/{memory_id}", response_model=MemoryItemResponse)
    def update_memory(
        memory_id: str,
        payload: MemoryUpdateRequest,
        identity: CurrentIdentity = Depends(current_identity),
    ):
        try:
            memory = memory_repository.update_memory(
                identity.user.user_id,
                memory_id,
                content=payload.content,
                mastery_level=payload.mastery_level,
            )
        except ValueError as error:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
        if memory is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="记忆不存在")
        return serialize_memory(memory)

    @app.delete("/api/v1/memories/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_memory(
        memory_id: str,
        identity: CurrentIdentity = Depends(current_identity),
    ) -> None:
        if not memory_repository.delete_user_memory(identity.user.user_id, memory_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="记忆不存在")

    # ---------- 管理员知识库运营 ----------

    @app.get(
        "/api/v1/admin/knowledge/documents",
        response_model=list[KnowledgeDocumentResponse],
    )
    def list_knowledge_documents(_: CurrentIdentity = Depends(admin_identity)):
        service = knowledge_service_provider.get()
        return [serialize_knowledge_document(doc) for doc in service.list_documents()]

    @app.post(
        "/api/v1/admin/knowledge/synchronize",
        response_model=list[KnowledgeDocumentResponse],
    )
    def synchronize_knowledge_documents(_: CurrentIdentity = Depends(admin_identity)):
        service = knowledge_service_provider.get()
        return [
            serialize_knowledge_document(doc) for doc in service.synchronize_existing_documents()
        ]

    @app.post(
        "/api/v1/admin/knowledge/upload",
        response_model=KnowledgeDocumentResponse,
    )
    def upload_knowledge_document(
        payload: KnowledgeUploadRequest,
        _: CurrentIdentity = Depends(admin_identity),
    ):
        try:
            content = base64.b64decode(payload.content_base64, validate=True)
            document = knowledge_service_provider.get().ingest_upload(payload.filename, content)
        except (binascii.Error, OSError, ValueError) as error:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(error) or "上传内容无效",
            ) from error
        return serialize_knowledge_document(document)

    @app.post(
        "/api/v1/admin/knowledge/documents/{document_id}/retry",
        response_model=KnowledgeDocumentResponse,
    )
    def retry_knowledge_document(
        document_id: str,
        _: CurrentIdentity = Depends(admin_identity),
    ):
        service = knowledge_service_provider.get()
        document = support_repository.get_knowledge_document(document_id)
        if document is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="知识文件不存在")
        try:
            return serialize_knowledge_document(service.index_file(document.source_path))
        except (OSError, ValueError) as error:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error

    @app.get(
        "/api/v1/admin/knowledge/documents/{document_id}/chunks",
        response_model=list[KnowledgeChunkResponse],
    )
    def list_knowledge_chunks(
        document_id: str,
        _: CurrentIdentity = Depends(admin_identity),
    ):
        try:
            return knowledge_service_provider.get().list_document_chunks(document_id)
        except ValueError as error:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error

    @app.post(
        "/api/v1/admin/knowledge/chunks/{chunk_id}/retry",
        response_model=KnowledgeChunkResponse,
    )
    def retry_knowledge_chunk(
        chunk_id: str,
        _: CurrentIdentity = Depends(admin_identity),
    ):
        try:
            return knowledge_service_provider.get().retry_chunk(chunk_id)
        except ValueError as error:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
        except RuntimeError as error:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error

    @app.delete(
        "/api/v1/admin/knowledge/documents/{document_id}",
        status_code=status.HTTP_204_NO_CONTENT,
    )
    def remove_knowledge_document(
        document_id: str,
        _: CurrentIdentity = Depends(admin_identity),
    ) -> None:
        try:
            knowledge_service_provider.get().remove_from_index(document_id)
        except ValueError as error:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error

    # ---------- 求职项目（Project Harness & 跨会话记忆） ----------

    @app.get("/api/v1/projects", response_model=list[ProjectResponse])
    def list_projects(identity: CurrentIdentity = Depends(current_identity)):
        return [
            ProjectResponse(**item.__dict__)
            for item in conversation_repository.list_projects(identity.user.user_id)
        ]

    @app.post(
        "/api/v1/projects",
        response_model=ProjectResponse,
        status_code=status.HTTP_201_CREATED,
    )
    def create_project(
        payload: ProjectCreateRequest,
        identity: CurrentIdentity = Depends(current_identity),
    ):
        try:
            created = conversation_repository.create_project(
                identity.user.user_id,
                name=payload.name,
                company=payload.company,
                role=payload.role,
                jd_summary=payload.jd_summary,
            )
        except ValueError as error:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
        return ProjectResponse(**created.__dict__)

    @app.patch("/api/v1/projects/{project_id}", response_model=ProjectResponse)
    def update_project(
        project_id: str,
        payload: ProjectUpdateRequest,
        identity: CurrentIdentity = Depends(current_identity),
    ):
        try:
            updated = conversation_repository.update_project(
                identity.user.user_id,
                project_id,
                name=payload.name,
                company=payload.company,
                role=payload.role,
                jd_summary=payload.jd_summary,
            )
        except ValueError as error:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
        if updated is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="求职项目不存在")
        return ProjectResponse(**updated.__dict__)

    @app.delete("/api/v1/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_project(
        project_id: str,
        identity: CurrentIdentity = Depends(current_identity),
    ) -> None:
        if not conversation_repository.delete_project(identity.user.user_id, project_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="求职项目不存在")

    @app.get("/api/v1/projects/{project_id}/memories", response_model=list[MemoryItemResponse])
    def list_project_memories(
        project_id: str,
        identity: CurrentIdentity = Depends(current_identity),
    ):
        if conversation_repository.get_project(identity.user.user_id, project_id) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="求职项目不存在")
        return [
            serialize_memory(item)
            for item in memory_repository.list_project_memories(identity.user.user_id, project_id)
        ]

    @app.post(
        "/api/v1/projects/{project_id}/memories",
        response_model=MemoryItemResponse,
        status_code=status.HTTP_201_CREATED,
    )
    def add_project_memory(
        project_id: str,
        payload: ProjectMemoryCreateRequest,
        identity: CurrentIdentity = Depends(current_identity),
    ):
        if conversation_repository.get_project(identity.user.user_id, project_id) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="求职项目不存在")
        key = payload.memory_key or f"note_{payload.topic[:24]}"
        item = memory_repository.upsert_project_memory(
            identity.user.user_id,
            project_id,
            memory_key=key,
            topic=payload.topic,
            content=payload.content,
            skill_id="manual_project_note",
        )
        return serialize_memory(item)

    # ---------- 会话管理 ----------

    @app.get("/api/v1/conversations", response_model=list[ConversationSummaryResponse])
    def list_conversations(
        project_id: str | None = Query(default=None),
        identity: CurrentIdentity = Depends(current_identity),
    ):
        return conversation_repository.list_conversations(
            identity.user.user_id,
            project_id=project_id,
        )

    @app.post(
        "/api/v1/conversations",
        response_model=ConversationSummaryResponse,
        status_code=status.HTTP_201_CREATED,
    )
    def create_conversation(
        payload: CreateConversationRequest,
        identity: CurrentIdentity = Depends(current_identity),
    ):
        try:
            return conversation_repository.create_conversation(
                identity.user.user_id,
                payload.title,
                project_id=payload.project_id,
            )
        except ValueError as error:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error

    @app.patch(
        "/api/v1/conversations/{conversation_id}",
        response_model=ConversationSummaryResponse,
    )
    def update_conversation(
        conversation_id: str,
        payload: UpdateConversationRequest,
        identity: CurrentIdentity = Depends(current_identity),
    ):
        try:
            kwargs: dict[str, Any] = {"title": payload.title}
            if payload.update_project:
                kwargs["project_id"] = payload.project_id
            updated = conversation_repository.update_conversation(
                identity.user.user_id,
                conversation_id,
                **kwargs,
            )
        except ValueError as error:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
        if updated is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="会话不存在")
        return ConversationSummaryResponse(**updated.__dict__)

    @app.get(
        "/api/v1/conversations/{conversation_id}",
        response_model=ConversationDetailResponse,
    )
    def get_conversation(
        conversation_id: str,
        identity: CurrentIdentity = Depends(current_identity),
    ):
        result = conversation_repository.get_conversation(identity.user.user_id, conversation_id)
        if result is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="会话不存在")
        conversation, messages = result
        return ConversationDetailResponse(
            conversation=ConversationSummaryResponse(**conversation.__dict__),
            messages=[ConversationMessageResponse(**message.__dict__) for message in messages],
        )

    @app.delete("/api/v1/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_conversation(
        conversation_id: str,
        identity: CurrentIdentity = Depends(current_identity),
    ) -> None:
        if not conversation_repository.delete_conversation(identity.user.user_id, conversation_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="会话不存在")
        memory_repository.delete_conversation_memory(identity.user.user_id, conversation_id)

    # ---------- LangGraph SSE 流式对话与 HITL 审批恢复 ----------

    @app.post("/api/v1/chat/stream")
    def stream_chat(
        payload: ChatRequest,
        identity: CurrentIdentity = Depends(current_identity),
    ) -> StreamingResponse:
        if payload.conversation_id:
            existing_conversation = conversation_repository.get_conversation(
                identity.user.user_id,
                payload.conversation_id,
            )
            if existing_conversation is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="会话不存在")
            conversation = existing_conversation[0]
            working_memory = memory_repository.get_working_context(
                identity.user.user_id,
                conversation.conversation_id,
            )
        else:
            try:
                conversation = conversation_repository.create_conversation(
                    identity.user.user_id,
                    payload.query,
                    project_id=payload.project_id,
                )
            except ValueError as error:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
            working_memory = WorkingMemory(
                summary="",
                recent_messages=[],
                summarized_message_count=0,
            )

        active_project = (
            conversation_repository.get_project(identity.user.user_id, conversation.project_id)
            if conversation.project_id
            else None
        )
        project_memories = (
            memory_repository.list_project_memories(identity.user.user_id, active_project.project_id)
            if active_project
            else []
        )
        sibling_digests = (
            conversation_repository.list_project_sibling_digests(
                identity.user.user_id,
                active_project.project_id,
                exclude_conversation_id=conversation.conversation_id,
                limit=5,
            )
            if active_project
            else []
        )

        profile_memories = memory_repository.list_active_memories(
            identity.user.user_id,
            memory_type="profile",
            limit=10,
        )
        weakness_memories = memory_repository.list_active_memories(
            identity.user.user_id,
            memory_type="weakness",
            limit=6,
        )
        memory_sections: list[str] = []
        if active_project is not None:
            proj_header = [f"当前所属求职项目：{active_project.name}"]
            if active_project.company or active_project.role:
                proj_header.append(f"目标公司/岗位：{active_project.company} {active_project.role}".strip())
            if active_project.jd_summary:
                proj_header.append(f"项目 JD 摘要：{active_project.jd_summary}")
            memory_sections.append("\n".join(proj_header))
        if project_memories:
            memory_sections.append(
                "同项目跨会话演进记忆（同一岗位下其他对话沉淀，请直接衔接使用）：\n"
                + "\n".join(
                    f"- [{m.topic} | v{m.version}] {m.content}" for m in project_memories
                )
            )
        if sibling_digests:
            memory_sections.append(
                "同项目其他会话最近进展：\n"
                + "\n".join(
                    f"- 《{item['title']}》：{item['digest']}" for item in sibling_digests
                )
            )
        if working_memory.summary:
            memory_sections.append("当前会话较早摘要：\n" + working_memory.summary)
        if profile_memories:
            memory_sections.append(
                "求职画像：\n" + "\n".join(f"- {m.content}" for m in profile_memories)
            )
        if weakness_memories:
            memory_sections.append(
                "待复习薄弱点：\n"
                + "\n".join(
                    f"- [{m.topic} | 掌握度 {m.mastery_level}/5] {m.content}"
                    for m in weakness_memories
                )
            )
        memory_context = "\n\n".join(memory_sections)

        user_message = conversation_repository.add_message(
            identity.user.user_id,
            conversation.conversation_id,
            role="user",
            content=payload.query,
        )

        def generate_events() -> Iterator[str]:
            answer_parts: list[str] = []
            traces: list[str] = []
            active_skill: str | None = None
            answer_succeeded = False
            waiting_approval = False
            try:
                yield encode_sse(
                    {
                        "type": "conversation",
                        "conversation_id": conversation.conversation_id,
                        "content": conversation.title,
                    }
                )
                orchestrator = agent_provider.get()
                for event in orchestrator.stream_run(
                    payload.query,
                    user_id=identity.user.user_id,
                    user_role=identity.role,
                    conversation_id=conversation.conversation_id,
                    conversation_history=working_memory.recent_messages,
                    memory_context=memory_context,
                    images=payload.images,
                ):
                    if event.get("skill_id"):
                        active_skill = str(event["skill_id"])
                    if event.get("type") == "trace":
                        traces.append(event.get("content", ""))
                    elif event.get("type") == "answer_reset":
                        answer_parts.clear()
                    elif event.get("type") == "answer_delta":
                        answer_parts.append(event.get("content", ""))
                    elif event.get("type") == "approval_required":
                        waiting_approval = True
                    elif event.get("type") == "answer_end":
                        answer_succeeded = True
                    elif event.get("type") == "error":
                        answer_parts.append(event.get("content", ""))
                    yield encode_sse(event)
            except Exception as error:
                logger.exception("流式对话处理失败：%s", error)
                error_message = "服务暂时不可用，请稍后重试。"
                answer_parts.append(error_message)
                yield encode_sse({"type": "error", "content": error_message})
            finally:
                answer = "".join(part for part in answer_parts if part)
                if answer and not waiting_approval:
                    assistant_message = conversation_repository.add_message(
                        identity.user.user_id,
                        conversation.conversation_id,
                        role="assistant",
                        content=answer,
                        traces=traces,
                        agent=active_skill or "offerpilot",
                    )
                    try:
                        memory_repository.refresh_conversation_summary(
                            identity.user.user_id,
                            conversation.conversation_id,
                            summarizer=semantic_memory_service.summarize,
                        )
                        if answer_succeeded:
                            for fact in semantic_memory_service.extract_profile_facts(payload.query):
                                memory_repository.upsert_profile_fact(
                                    identity.user.user_id,
                                    profile_key=fact.key,
                                    content=fact.content,
                                    source_message_ids=[user_message.message_id],
                                    confidence=fact.confidence,
                                )
                            for weakness in semantic_memory_service.extract_weaknesses(payload.query):
                                memory_repository.upsert_weakness_episode(
                                    identity.user.user_id,
                                    topic=weakness.topic,
                                    summary=weakness.summary,
                                    company_tag=weakness.company_tag,
                                    mastery_level=weakness.mastery_level,
                                    conversation_id=conversation.conversation_id,
                                    source_message_ids=[
                                        user_message.message_id,
                                        assistant_message.message_id,
                                    ],
                                    skill_id=active_skill or "interview_postmortem",
                                )
                            if active_project is not None:
                                evolved_updates = evolve_project_memory(
                                    project_name=active_project.name,
                                    query=payload.query,
                                    answer=answer,
                                    existing_memories=project_memories,
                                    active_skill=active_skill,
                                    model=agent_provider.get()._resolve_model(),
                                )
                                for upd in evolved_updates:
                                    memory_repository.upsert_project_memory(
                                        identity.user.user_id,
                                        active_project.project_id,
                                        memory_key=upd.memory_key,
                                        topic=upd.topic,
                                        content=upd.content,
                                        conversation_id=conversation.conversation_id,
                                        source_message_ids=[
                                            user_message.message_id,
                                            assistant_message.message_id,
                                        ],
                                        confidence=upd.confidence,
                                        skill_id=active_skill or "project_memory_evolve",
                                    )
                                    if (
                                        upd.memory_key == "jd_core_requirements"
                                        and not active_project.jd_summary
                                    ):
                                        conversation_repository.update_project(
                                            identity.user.user_id,
                                            active_project.project_id,
                                            jd_summary=upd.content,
                                        )
                        memory_repository.compact_memories()
                    except Exception as error:
                        logger.exception("对话记忆更新失败：%s", error)

        return StreamingResponse(
            generate_events(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )

    @app.post("/api/v1/runs/{run_id}/approve")
    def approve_run(
        run_id: str,
        payload: ApprovalDecisionRequest,
        identity: CurrentIdentity = Depends(current_identity),
    ) -> StreamingResponse:
        orchestrator = agent_provider.get()
        trace = support_repository.get_run_trace(identity.user.user_id, run_id)
        conversation_id = trace.conversation_id if trace else None

        def generate_resumed() -> Iterator[str]:
            answer_parts: list[str] = []
            traces: list[str] = []
            try:
                for event in orchestrator.resume_approval(
                    run_id,
                    user_id=identity.user.user_id,
                    decision=payload.decision,
                    edited_content=payload.edited_content,
                ):
                    if event.get("type") == "trace":
                        traces.append(event.get("content", ""))
                    elif event.get("type") == "answer_reset":
                        answer_parts.clear()
                    elif event.get("type") == "answer_delta":
                        answer_parts.append(event.get("content", ""))
                    yield encode_sse(event)
            except PermissionError as error:
                yield encode_sse({"type": "error", "content": str(error)})
            except KeyError as error:
                yield encode_sse({"type": "error", "content": str(error)})
            except Exception as error:
                logger.exception("审批恢复执行失败：%s", error)
                yield encode_sse({"type": "error", "content": "审批恢复执行失败，请稍后重试。"})
            finally:
                answer = "".join(part for part in answer_parts if part)
                if answer and conversation_id:
                    try:
                        conversation_repository.add_message(
                            identity.user.user_id,
                            conversation_id,
                            role="assistant",
                            content=answer,
                            traces=traces,
                            agent="code_grounded_resume",
                        )
                    except Exception as error:
                        logger.warning("审批结果写回会话失败：%s", error)

        return StreamingResponse(
            generate_resumed(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )

    return app
