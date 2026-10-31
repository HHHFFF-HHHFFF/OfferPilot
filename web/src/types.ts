export type CurrentUser = {
  user_id: string;
  display_name: string;
  target_role: string;
  role: string;
};

export type RuntimeSettings = {
  base_url: string;
  chat_model_name: string;
  embedding_model_name: string;
  api_protocol: "chat_completions" | "responses";
  request_timeout_seconds: number;
  enable_vision: boolean;
  has_api_key: boolean;
  api_key_masked: string;
  workspace_root: string;
};

export type ConnectionTestResult = {
  ok: boolean;
  latency_ms: number;
  protocol: string;
  model: string;
  message: string;
  preview: string;
};

export type ThinkingStep = {
  round: number;
  elapsed_ms: number;
  stage: string;
  content: string;
};

export type TokenResponse = {
  access_token: string;
  token_type: string;
  expires_in: number;
};

export type PlanStep = {
  step_id: string;
  title: string;
  tool_or_action: string;
  depends_on: string[];
  status: "pending" | "running" | "done" | "failed" | "skipped";
};

export type ToolEventRecord = {
  tool_name: string;
  source: string;
  status: "running" | "done" | "fallback" | "blocked";
  duration_ms: number;
  security_flagged?: boolean;
  summary: string;
};

export type PendingApproval = {
  approval_id: string;
  action_type: string;
  target_path: string;
  title: string;
  diff_preview: string;
  content: string;
  content_hash?: string;
  verification_mode?: "llm_and_rule" | "rule_only" | "failed" | "pending";
  verification_feedback?: string;
  evidence_sources?: string[];
};

export type AgentEvent = {
  type:
    | "conversation"
    | "run_meta"
    | "plan_update"
    | "skill_activated"
    | "tool_event"
    | "thinking_step"
    | "trace"
    | "approval_required"
    | "answer_start"
    | "answer_reset"
    | "answer_delta"
    | "answer_end"
    | "error";
  agent?: string;
  run_id?: string;
  trace_id?: string;
  conversation_id?: string;
  route_mode?: string;
  skill_id?: string;
  skill_name?: string;
  allowed_tools?: string[];
  steps?: PlanStep[];
  round?: number;
  elapsed_ms?: number;
  stage?: string;
  tool_name?: string;
  source?: string;
  status?: "running" | "done" | "fallback" | "blocked";
  duration_ms?: number;
  security_flagged?: boolean;
  summary?: string;
  approval?: PendingApproval;
  latency_ms?: number;
  content: string;
};

export type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  images?: string[];
  thinkingSteps?: ThinkingStep[];
  startedAtMs?: number;
  totalElapsedMs?: number;
  traces?: string[];
  planSteps?: PlanStep[];
  toolEvents?: ToolEventRecord[];
  activeSkillName?: string;
  routeMode?: string;
  runId?: string;
  pendingApproval?: PendingApproval | null;
  approvalResolved?: "approved" | "rejected" | null;
  agent?: string;
  pending?: boolean;
  error?: boolean;
};

export type JobProject = {
  project_id: string;
  name: string;
  company: string;
  role: string;
  jd_summary: string;
  conversation_count: number;
  memory_count: number;
  created_at: string;
  updated_at: string;
};

export type ConversationSummary = {
  conversation_id: string;
  project_id?: string | null;
  title: string;
  preview: string;
  created_at: string;
  updated_at: string;
};

export type ConversationDetail = {
  conversation: ConversationSummary;
  messages: Array<{
    message_id: string;
    role: "user" | "assistant";
    content: string;
    traces: string[];
    agent: string | null;
    created_at: string;
  }>;
};

export type KnowledgeDocument = {
  document_id: string;
  filename: string;
  status: "indexed" | "failed" | "blocked" | "removed" | string;
  chunk_count: number;
  risk_level: string;
  failure_reason: string | null;
  category?: string;
  created_at: string;
  updated_at: string;
};

export type KnowledgeChunk = {
  chunk_id: string;
  content_hash: string;
  content: string;
  status: "indexed" | "failed" | "pending" | string;
  failure_reason: string | null;
  retry_count: number;
  chunk_order: number;
  page: number | null;
  source_name: string;
  updated_at: string;
};

export type MemoryItem = {
  memory_id: string;
  scope_key: string;
  conversation_id: string | null;
  memory_type: "profile" | "weakness" | string;
  memory_key: string;
  agent_name: string;
  skill_id: string;
  topic: string;
  company_tag: string;
  mastery_level: number;
  next_review_at: string | null;
  content: string;
  confidence: number;
  version: number;
  created_at: string;
  updated_at: string;
  expires_at: string | null;
};

export type SkillSummary = {
  skill_id: string;
  name: string;
  description: string;
  allowed_tools: string[];
  required_mcp: string[];
  risk_level: string;
  references: string[];
};

export type MCPServerStatus = {
  name: string;
  namespace: string;
  transport: string;
  description: string;
  enabled: boolean;
  healthy: boolean;
  tools: string[];
  last_error: string | null;
  last_latency_ms: number | null;
};

export type JobApplication = {
  application_id: string;
  company: string;
  role: string;
  jd_url: string;
  jd_summary: string;
  stage: string;
  resume_version_id: string | null;
  created_at: string;
  updated_at: string;
};
