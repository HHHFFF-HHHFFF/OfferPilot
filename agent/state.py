"""OfferPilot LangGraph 显式状态定义与结构化契约。"""

from __future__ import annotations

import operator
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field


class PlanStep(TypedDict):
    step_id: str
    title: str
    tool_or_action: str
    depends_on: list[str]
    status: Literal["pending", "running", "done", "failed", "skipped"]


class ToolDispatchItem(TypedDict):
    step_id: str
    tool_name: str
    arguments: dict[str, Any]


class ToolArtifact(TypedDict):
    step_id: str
    tool_name: str
    source: str
    summary: str
    raw_chars: int
    untrusted: bool
    security_flagged: bool
    status: Literal["done", "fallback", "blocked"]


class ToolCallRecord(TypedDict):
    tool_name: str
    source: str
    arguments: dict[str, Any]
    status: Literal["done", "fallback", "blocked"]
    duration_ms: int
    summary: str
    security_flagged: bool


class PendingApproval(TypedDict, total=False):
    approval_id: str
    action_type: Literal["write_resume", "update_application", "write_note"]
    target_path: str
    title: str
    diff_preview: str
    content: str
    content_hash: str
    verification_mode: Literal["llm_and_rule", "rule_only", "failed", "pending"]
    verification_feedback: str
    evidence_sources: list[str]
    payload: dict[str, Any]


class OfferPilotState(TypedDict, total=False):
    run_id: str
    trace_id: str
    user_id: str
    user_role: str
    conversation_id: str | None
    query: str
    images: list[str]
    memory_context: str
    conversation_history: list[dict[str, str]]
    messages: Annotated[list[BaseMessage], add_messages]

    # 路由与规划
    route_mode: Literal["fast_path", "plan_execute"]
    route_reason: str
    plan: list[PlanStep]

    # 渐进式 Skill 与动态权限边界
    active_skill_id: str | None
    active_skill_name: str
    active_skill_instruction: str
    allowed_tools: list[str]
    tool_dispatch_queue: list[ToolDispatchItem]

    # 并行工具产物与审计记录（Reducer 自动汇聚）
    artifacts: Annotated[list[ToolArtifact], operator.add]
    tool_calls: Annotated[list[ToolCallRecord], operator.add]

    # 子图评审与 Verifier 证据核验
    draft_output: str
    critic_notes: str
    verification_passed: bool
    verification_mode: Literal["llm_and_rule", "rule_only", "failed"]
    verification_feedback: str
    unsupported_claims: list[str]
    retry_count: int
    max_retries: int

    # HITL 人工审批
    pending_approval: PendingApproval | None
    approval_decision: Literal["approved", "rejected", "edited"] | None
    approval_edited_content: str | None
    commit_result: str

    # 最终输出与统计
    final_answer: str
    input_tokens: int
    output_tokens: int


class PlannerDecision(BaseModel):
    route_mode: Literal["fast_path", "plan_execute"] = Field(
        description="简单单点查询走 fast_path，多源分析/改简历/复盘走 plan_execute"
    )
    skill_id: str | None = Field(
        default=None,
        description="命中的 L1 Skill ID，fast_path 可为空",
    )
    reason: str = Field(default="", description="路由与规划原因")
    steps: list[str] = Field(default_factory=list, description="高层执行步骤标题")


class VerifierDecision(BaseModel):
    passed: bool = Field(description="草稿是否通过证据核验与安全校验")
    feedback: str = Field(default="", description="核验说明或打回修正建议")
    unsupported_claims: list[str] = Field(default_factory=list, description="缺少源码或知识库依据的表述")
