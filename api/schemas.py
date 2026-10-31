"""OfferPilot HTTP 接口的请求与响应数据契约。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=8, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class CurrentUserResponse(BaseModel):
    user_id: str
    display_name: str
    target_role: str
    role: str


class UpdateProfileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(default=None, min_length=1, max_length=60)
    target_role: str | None = Field(default=None, min_length=1, max_length=120)


class RuntimeSettingsResponse(BaseModel):
    base_url: str
    chat_model_name: str
    embedding_model_name: str
    api_protocol: Literal["chat_completions", "responses"]
    request_timeout_seconds: int
    enable_vision: bool
    has_api_key: bool
    api_key_masked: str
    workspace_root: str


class RuntimeSettingsUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_url: str | None = Field(default=None, min_length=8, max_length=300)
    chat_model_name: str | None = Field(default=None, min_length=1, max_length=100)
    api_key: str | None = Field(default=None, max_length=256)
    api_protocol: Literal["chat_completions", "responses"] | None = None
    request_timeout_seconds: int | None = Field(default=None, ge=15, le=300)
    enable_vision: bool | None = None


class ConnectionTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_url: str | None = Field(default=None, max_length=300)
    api_key: str | None = Field(default=None, max_length=256)
    chat_model_name: str | None = Field(default=None, max_length=100)
    api_protocol: Literal["chat_completions", "responses"] | None = None
    request_timeout_seconds: int | None = Field(default=None, ge=15, le=300)


class ConnectionTestResponse(BaseModel):
    ok: bool
    latency_ms: int
    protocol: str
    model: str
    message: str
    preview: str = ""


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=6000)
    conversation_id: str | None = Field(default=None, min_length=1, max_length=64)
    project_id: str | None = Field(default=None, min_length=1, max_length=64)
    images: list[str] = Field(default_factory=list, max_length=4)


class ApprovalDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approved", "rejected", "edited"]
    edited_content: str | None = Field(default=None, max_length=30000)


class ProjectCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    company: str = Field(default="", max_length=100)
    role: str = Field(default="", max_length=150)
    jd_summary: str = Field(default="", max_length=2000)


class ProjectUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=80)
    company: str | None = Field(default=None, max_length=100)
    role: str | None = Field(default=None, max_length=150)
    jd_summary: str | None = Field(default=None, max_length=2000)


class ProjectResponse(BaseModel):
    project_id: str
    name: str
    company: str
    role: str
    jd_summary: str
    conversation_count: int
    memory_count: int
    created_at: str
    updated_at: str


class ProjectMemoryCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: str = Field(min_length=1, max_length=60)
    content: str = Field(min_length=1, max_length=1200)
    memory_key: str | None = Field(default=None, max_length=64)


class CreateConversationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    project_id: str | None = Field(default=None, max_length=64)


class UpdateConversationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=80)
    project_id: str | None = Field(default=None, max_length=64)
    update_project: bool = Field(default=False)


class ConversationSummaryResponse(BaseModel):
    conversation_id: str
    project_id: str | None = None
    title: str
    preview: str
    created_at: str
    updated_at: str


class ConversationMessageResponse(BaseModel):
    message_id: str
    role: str
    content: str
    traces: list[str]
    agent: str | None
    created_at: str


class ConversationDetailResponse(BaseModel):
    conversation: ConversationSummaryResponse
    messages: list[ConversationMessageResponse]


class KnowledgeDocumentResponse(BaseModel):
    document_id: str
    filename: str
    status: str
    chunk_count: int
    risk_level: str
    failure_reason: str | None
    category: str = "general"
    created_at: str
    updated_at: str


class KnowledgeChunkResponse(BaseModel):
    chunk_id: str
    content_hash: str
    content: str
    status: str
    failure_reason: str | None
    retry_count: int
    chunk_order: int
    page: int | None
    source_name: str
    updated_at: str


class KnowledgeUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=255)
    content_base64: str = Field(min_length=1)


class MemoryItemResponse(BaseModel):
    memory_id: str
    scope_key: str
    conversation_id: str | None
    memory_type: str
    memory_key: str
    agent_name: str
    skill_id: str
    topic: str
    company_tag: str
    mastery_level: int
    next_review_at: str | None
    content: str
    confidence: float
    version: int
    created_at: str
    updated_at: str
    expires_at: str | None


class MemoryUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str | None = Field(default=None, min_length=1, max_length=2000)
    mastery_level: int | None = Field(default=None, ge=1, le=5)


class ApplicationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company: str = Field(min_length=1, max_length=100)
    role: str = Field(min_length=1, max_length=150)
    jd_url: str = Field(default="", max_length=500)
    jd_summary: str = Field(default="", max_length=2000)
    stage: str = Field(default="preparing", max_length=40)


class ApplicationUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage: str | None = Field(default=None, max_length=40)
    jd_summary: str | None = Field(default=None, max_length=2000)
    resume_version_id: str | None = Field(default=None, max_length=64)


class ApplicationResponse(BaseModel):
    application_id: str
    company: str
    role: str
    jd_url: str
    jd_summary: str
    stage: str
    resume_version_id: str | None
    created_at: str
    updated_at: str


class SkillSummaryResponse(BaseModel):
    skill_id: str
    name: str
    description: str
    allowed_tools: list[str]
    required_mcp: list[str]
    risk_level: str
    references: list[str]


class MCPServerStatusResponse(BaseModel):
    name: str
    namespace: str
    transport: str
    description: str
    enabled: bool
    healthy: bool
    tools: list[str]
    last_error: str | None
    last_latency_ms: int | None


class RunTraceResponse(BaseModel):
    run_id: str
    trace_id: str
    conversation_id: str | None
    route_mode: str
    active_skill_id: str | None
    step_count: int
    tool_calls: list[dict[str, Any]]
    input_tokens: int
    output_tokens: int
    latency_ms: int
    status: str
    created_at: str
