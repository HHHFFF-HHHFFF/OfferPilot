import type {
  AgentEvent,
  ConnectionTestResult,
  ConversationDetail,
  ConversationSummary,
  CurrentUser,
  JobApplication,
  JobProject,
  KnowledgeChunk,
  KnowledgeDocument,
  MCPServerStatus,
  MemoryItem,
  RuntimeSettings,
  SkillSummary,
  TokenResponse,
} from "../types";

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000").replace(
  /\/$/,
  "",
);

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function readError(response: Response): Promise<string> {
  try {
    const payload = (await response.json()) as { detail?: string };
    return payload.detail || "请求失败，请稍后重试";
  } catch {
    return "请求失败，请稍后重试";
  }
}

async function requestJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, init);
  if (!response.ok) {
    throw new ApiError(await readError(response), response.status);
  }
  return (await response.json()) as T;
}

function authHeaders(token: string): HeadersInit {
  return {
    Authorization: `Bearer ${token}`,
    "Content-Type": "application/json",
  };
}

export function login(userId: string, password: string): Promise<TokenResponse> {
  return requestJson<TokenResponse>("/api/v1/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ user_id: userId, password }),
  });
}

export function getCurrentUser(token: string): Promise<CurrentUser> {
  return requestJson<CurrentUser>("/api/v1/users/me", {
    headers: authHeaders(token),
  });
}

export function updateCurrentUser(
  token: string,
  payload: { display_name?: string; target_role?: string },
): Promise<CurrentUser> {
  return requestJson<CurrentUser>("/api/v1/users/me", {
    method: "PATCH",
    headers: authHeaders(token),
    body: JSON.stringify(payload),
  });
}

export function getRuntimeSettings(token: string): Promise<RuntimeSettings> {
  return requestJson<RuntimeSettings>("/api/v1/settings/runtime", {
    headers: authHeaders(token),
  });
}

export function updateRuntimeSettings(
  token: string,
  payload: {
    base_url?: string;
    chat_model_name?: string;
    api_key?: string;
    api_protocol?: "chat_completions" | "responses";
    request_timeout_seconds?: number;
    enable_vision?: boolean;
  },
): Promise<RuntimeSettings> {
  return requestJson<RuntimeSettings>("/api/v1/settings/runtime", {
    method: "PATCH",
    headers: authHeaders(token),
    body: JSON.stringify(payload),
  });
}

export function testRuntimeConnection(
  token: string,
  payload: {
    base_url?: string;
    api_key?: string;
    chat_model_name?: string;
    api_protocol?: "chat_completions" | "responses";
    request_timeout_seconds?: number;
  },
): Promise<ConnectionTestResult> {
  return requestJson<ConnectionTestResult>("/api/v1/settings/test-connection", {
    method: "POST",
    headers: authHeaders(token),
    body: JSON.stringify(payload),
  });
}

export function listSkills(token: string): Promise<SkillSummary[]> {
  return requestJson<SkillSummary[]>("/api/v1/skills", {
    headers: authHeaders(token),
  });
}

export function getMcpStatus(token: string, probe = false): Promise<MCPServerStatus[]> {
  return requestJson<MCPServerStatus[]>(`/api/v1/mcp/status?probe=${probe ? "true" : "false"}`, {
    headers: authHeaders(token),
  });
}

export function listApplications(token: string): Promise<JobApplication[]> {
  return requestJson<JobApplication[]>("/api/v1/applications", {
    headers: authHeaders(token),
  });
}

export function createApplication(
  token: string,
  payload: { company: string; role: string; jd_url?: string; jd_summary?: string; stage?: string },
): Promise<JobApplication> {
  return requestJson<JobApplication>("/api/v1/applications", {
    method: "POST",
    headers: authHeaders(token),
    body: JSON.stringify(payload),
  });
}

export function updateApplicationStage(
  token: string,
  applicationId: string,
  stage: string,
): Promise<JobApplication> {
  return requestJson<JobApplication>(`/api/v1/applications/${applicationId}`, {
    method: "PATCH",
    headers: authHeaders(token),
    body: JSON.stringify({ stage }),
  });
}

export async function deleteApplication(token: string, applicationId: string): Promise<void> {
  const response = await fetch(`${API_BASE_URL}/api/v1/applications/${applicationId}`, {
    method: "DELETE",
    headers: authHeaders(token),
  });
  if (!response.ok) {
    throw new ApiError(await readError(response), response.status);
  }
}

export function listProjects(token: string): Promise<JobProject[]> {
  return requestJson<JobProject[]>("/api/v1/projects", {
    headers: authHeaders(token),
  });
}

export function createProject(
  token: string,
  payload: { name: string; company?: string; role?: string; jd_summary?: string },
): Promise<JobProject> {
  return requestJson<JobProject>("/api/v1/projects", {
    method: "POST",
    headers: authHeaders(token),
    body: JSON.stringify(payload),
  });
}

export function updateProject(
  token: string,
  projectId: string,
  payload: { name?: string; company?: string; role?: string; jd_summary?: string },
): Promise<JobProject> {
  return requestJson<JobProject>(`/api/v1/projects/${projectId}`, {
    method: "PATCH",
    headers: authHeaders(token),
    body: JSON.stringify(payload),
  });
}

export async function deleteProject(token: string, projectId: string): Promise<void> {
  const response = await fetch(`${API_BASE_URL}/api/v1/projects/${projectId}`, {
    method: "DELETE",
    headers: authHeaders(token),
  });
  if (!response.ok) {
    throw new ApiError(await readError(response), response.status);
  }
}

export function listProjectMemories(token: string, projectId: string): Promise<MemoryItem[]> {
  return requestJson<MemoryItem[]>(`/api/v1/projects/${projectId}/memories`, {
    headers: authHeaders(token),
  });
}

export function addProjectMemory(
  token: string,
  projectId: string,
  payload: { topic: string; content: string; memory_key?: string },
): Promise<MemoryItem> {
  return requestJson<MemoryItem>(`/api/v1/projects/${projectId}/memories`, {
    method: "POST",
    headers: authHeaders(token),
    body: JSON.stringify(payload),
  });
}

export function listConversations(token: string): Promise<ConversationSummary[]> {
  return requestJson<ConversationSummary[]>("/api/v1/conversations", {
    headers: authHeaders(token),
  });
}

export function createConversation(
  token: string,
  title: string,
  projectId?: string | null,
): Promise<ConversationSummary> {
  return requestJson<ConversationSummary>("/api/v1/conversations", {
    method: "POST",
    headers: authHeaders(token),
    body: JSON.stringify({ title, project_id: projectId || null }),
  });
}

export function updateConversation(
  token: string,
  conversationId: string,
  payload: { title?: string; project_id?: string | null; update_project?: boolean },
): Promise<ConversationSummary> {
  return requestJson<ConversationSummary>(`/api/v1/conversations/${conversationId}`, {
    method: "PATCH",
    headers: authHeaders(token),
    body: JSON.stringify(payload),
  });
}

export function getConversation(token: string, conversationId: string): Promise<ConversationDetail> {
  return requestJson<ConversationDetail>(`/api/v1/conversations/${conversationId}`, {
    headers: authHeaders(token),
  });
}

export async function deleteConversation(token: string, conversationId: string): Promise<void> {
  const response = await fetch(`${API_BASE_URL}/api/v1/conversations/${conversationId}`, {
    method: "DELETE",
    headers: authHeaders(token),
  });
  if (!response.ok) {
    throw new ApiError(await readError(response), response.status);
  }
}

export function listKnowledgeDocuments(token: string): Promise<KnowledgeDocument[]> {
  return requestJson<KnowledgeDocument[]>("/api/v1/admin/knowledge/documents", {
    headers: authHeaders(token),
  });
}

export function synchronizeKnowledgeDocuments(token: string): Promise<KnowledgeDocument[]> {
  return requestJson<KnowledgeDocument[]>("/api/v1/admin/knowledge/synchronize", {
    method: "POST",
    headers: authHeaders(token),
  });
}

function readFileAsBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result || "");
      const content = result.split(",", 2)[1];
      if (!content) reject(new Error("无法读取上传文件"));
      else resolve(content);
    };
    reader.onerror = () => reject(new Error("无法读取上传文件"));
    reader.readAsDataURL(file);
  });
}

export async function uploadKnowledgeDocument(
  token: string,
  file: File,
): Promise<KnowledgeDocument> {
  const contentBase64 = await readFileAsBase64(file);
  return requestJson<KnowledgeDocument>("/api/v1/admin/knowledge/upload", {
    method: "POST",
    headers: authHeaders(token),
    body: JSON.stringify({ filename: file.name, content_base64: contentBase64 }),
  });
}

export function retryKnowledgeDocument(
  token: string,
  documentId: string,
): Promise<KnowledgeDocument> {
  return requestJson<KnowledgeDocument>(
    `/api/v1/admin/knowledge/documents/${documentId}/retry`,
    { method: "POST", headers: authHeaders(token) },
  );
}

export function listKnowledgeChunks(token: string, documentId: string): Promise<KnowledgeChunk[]> {
  return requestJson<KnowledgeChunk[]>(
    `/api/v1/admin/knowledge/documents/${documentId}/chunks`,
    { headers: authHeaders(token) },
  );
}

export function retryKnowledgeChunk(token: string, chunkId: string): Promise<KnowledgeChunk> {
  return requestJson<KnowledgeChunk>(`/api/v1/admin/knowledge/chunks/${chunkId}/retry`, {
    method: "POST",
    headers: authHeaders(token),
  });
}

export async function removeKnowledgeDocument(token: string, documentId: string): Promise<void> {
  const response = await fetch(
    `${API_BASE_URL}/api/v1/admin/knowledge/documents/${documentId}`,
    { method: "DELETE", headers: authHeaders(token) },
  );
  if (!response.ok) {
    throw new ApiError(await readError(response), response.status);
  }
}

export function listMemories(token: string): Promise<MemoryItem[]> {
  return requestJson<MemoryItem[]>("/api/v1/memories", {
    headers: authHeaders(token),
  });
}

export function updateMemory(
  token: string,
  memoryId: string,
  payload: { content?: string; mastery_level?: number },
): Promise<MemoryItem> {
  return requestJson<MemoryItem>(`/api/v1/memories/${memoryId}`, {
    method: "PATCH",
    headers: authHeaders(token),
    body: JSON.stringify(payload),
  });
}

export async function deleteMemory(token: string, memoryId: string): Promise<void> {
  const response = await fetch(`${API_BASE_URL}/api/v1/memories/${memoryId}`, {
    method: "DELETE",
    headers: authHeaders(token),
  });
  if (!response.ok) {
    throw new ApiError(await readError(response), response.status);
  }
}

async function consumeSseResponse(
  response: Response,
  onEvent: (event: AgentEvent) => void,
): Promise<void> {
  if (!response.ok) {
    throw new ApiError(await readError(response), response.status);
  }
  if (!response.body) {
    throw new ApiError("浏览器不支持流式响应", 500);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let bufferedText = "";

  function consumeEventBlock(block: string) {
    const dataLines = block
      .split("\n")
      .filter((line) => line.startsWith("data:"))
      .map((line) => line.slice(5).trimStart());
    if (dataLines.length) {
      onEvent(JSON.parse(dataLines.join("\n")) as AgentEvent);
    }
  }

  while (true) {
    const { done, value } = await reader.read();
    bufferedText += decoder.decode(value, { stream: !done });
    const blocks = bufferedText.replace(/\r\n/g, "\n").split("\n\n");
    bufferedText = blocks.pop() || "";
    for (const block of blocks) {
      if (block.trim()) consumeEventBlock(block);
    }
    if (done) {
      break;
    }
  }

  if (bufferedText.trim()) {
    consumeEventBlock(bufferedText);
  }
}

export async function streamChat(options: {
  token: string;
  query: string;
  conversationId: string;
  projectId?: string | null;
  images?: string[];
  signal: AbortSignal;
  onEvent: (event: AgentEvent) => void;
}): Promise<void> {
  const response = await fetch(`${API_BASE_URL}/api/v1/chat/stream`, {
    method: "POST",
    headers: authHeaders(options.token),
    body: JSON.stringify({
      query: options.query,
      conversation_id: options.conversationId,
      project_id: options.projectId || null,
      images: options.images || [],
    }),
    signal: options.signal,
  });
  await consumeSseResponse(response, options.onEvent);
}

export async function approveRunStream(options: {
  token: string;
  runId: string;
  decision: "approved" | "rejected";
  onEvent: (event: AgentEvent) => void;
}): Promise<void> {
  const response = await fetch(`${API_BASE_URL}/api/v1/runs/${options.runId}/approve`, {
    method: "POST",
    headers: authHeaders(options.token),
    body: JSON.stringify({ decision: options.decision }),
  });
  await consumeSseResponse(response, options.onEvent);
}
