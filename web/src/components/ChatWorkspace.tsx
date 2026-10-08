import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import ReactMarkdown from "react-markdown";

import {
  ApiError,
  approveRunStream,
  createConversation,
  deleteConversation,
  getConversation,
  listConversations,
  streamChat,
} from "../lib/api";
import type {
  AgentEvent,
  ChatMessage,
  ConversationSummary,
  CurrentUser,
  PendingApproval,
  PlanStep,
  ToolEventRecord,
} from "../types";
import {
  ChatIcon,
  ChevronIcon,
  DatabaseIcon,
  DeviceIcon,
  LogoutIcon,
  MemoryIcon,
  NewChatIcon,
  SendIcon,
  ShieldIcon,
  SparklesIcon,
  StopIcon,
  TrashIcon,
} from "./Icons";

type ChatWorkspaceProps = {
  token: string;
  user: CurrentUser;
  onLogout: () => void;
  onOpenMemories: () => void;
  onOpenMcpSkills: () => void;
  onOpenKnowledgeBase?: () => void;
};

const QUICK_PROMPTS = [
  "帮我分析字节 AI 应用开发岗 JD（要求熟悉 LangGraph、MCP、Skills 与混合 RAG），对比我的简历和知识库输出匹配度与缺口",
  "结合我本地源码，按字节 AI 工程师 JD 改写简历项目经历并生成新版简历（等待我审批落盘）",
  "复盘今天腾讯一面：问到 LangGraph Checkpointer 并发恢复和 MCP 安全性时没答好，帮我归因并沉淀薄弱点",
];

const AGENT_LABELS: Record<string, string> = {
  offerpilot: "OfferPilot 编排器",
  jd_gap_analysis: "JD 深度解码 Skill",
  code_grounded_resume: "代码级改简历 Skill",
  interview_postmortem: "面试复盘 Skill",
};

function createId(): string {
  return crypto.randomUUID();
}

function welcomeMessage(user: CurrentUser): ChatMessage {
  return {
    id: createId(),
    role: "assistant",
    content: `你好，${user.display_name}（目标岗位：${user.target_role}）。\n\n我是 **OfferPilot** —— 基于 **LangGraph StateGraph + 双向 MCP + 渐进式 Skills** 构建的个人 AI 求职工作台。你可以直接粘贴目标岗位 JD、要求我结合本地代码改写简历（支持 Diff 审批落盘），或粘贴面试复盘让我沉淀到遗忘曲线薄弱点记忆。`,
    agent: "offerpilot",
  };
}

function PlanAndToolPanel({
  planSteps,
  toolEvents,
  traces,
  activeSkillName,
  routeMode,
  pending,
}: {
  planSteps?: PlanStep[];
  toolEvents?: ToolEventRecord[];
  traces?: string[];
  activeSkillName?: string;
  routeMode?: string;
  pending: boolean;
}) {
  const [expanded, setExpanded] = useState(pending);

  useEffect(() => {
    setExpanded(pending);
  }, [pending]);

  const hasContent = Boolean(
    (planSteps && planSteps.length) ||
      (toolEvents && toolEvents.length) ||
      (traces && traces.length),
  );
  if (!hasContent) return null;

  return (
    <div className={`trace-panel ${expanded ? "trace-panel--open" : ""}`}>
      <button type="button" className="trace-toggle" onClick={() => setExpanded((v) => !v)}>
        <span>
          <SparklesIcon />{" "}
          {pending ? "LangGraph 编排执行中" : "查看编排计划与 MCP 工具 Trace"}
          {routeMode ? ` · ${routeMode}` : ""}
          {activeSkillName ? ` · ${activeSkillName}` : ""}
        </span>
        <ChevronIcon />
      </button>
      {expanded && (
        <div className="op-trace-body">
          {planSteps && planSteps.length > 0 && (
            <div className="op-plan-strip">
              {planSteps.map((step, idx) => (
                <div key={step.step_id} className={`op-plan-step op-plan-step--${step.status}`}>
                  <span className="op-plan-idx">{idx + 1}</span>
                  <span>{step.title}</span>
                </div>
              ))}
            </div>
          )}
          {toolEvents && toolEvents.length > 0 && (
            <div className="op-tool-chips">
              {toolEvents.map((tool, index) => (
                <span
                  key={`${tool.tool_name}-${index}`}
                  className={`op-tool-chip op-tool-chip--${tool.status}`}
                  title={tool.summary}
                >
                  <strong>{tool.tool_name}</strong>
                  <small>
                    {tool.source} · {tool.duration_ms}ms
                    {tool.security_flagged ? " · 安全拦截/告警" : ""}
                  </small>
                </span>
              ))}
            </div>
          )}
          {traces && traces.length > 0 && (
            <ol className="trace-list">
              {traces.map((trace, index) => (
                <li key={`${trace}-${index}`}>{trace}</li>
              ))}
            </ol>
          )}
        </div>
      )}
    </div>
  );
}

function ApprovalCard({
  approval,
  resolved,
  busy,
  onDecide,
}: {
  approval: PendingApproval;
  resolved?: "approved" | "rejected" | null;
  busy: boolean;
  onDecide: (decision: "approved" | "rejected") => void;
}) {
  return (
    <div className="op-approval-card" role="region" aria-label="人工审批卡片">
      <div className="op-approval-header">
        <div>
          <span className="op-approval-badge">LangGraph HITL · interrupt() 已挂起</span>
          <h4>{approval.title}</h4>
          <small>目标工作区路径：{approval.target_path}（不覆盖主简历 resume_master.md）</small>
        </div>
        {resolved && (
          <span className={`op-approval-result op-approval-result--${resolved}`}>
            {resolved === "approved" ? "已批准落盘" : "已取消写入"}
          </span>
        )}
      </div>
      <pre className="op-diff-preview">{approval.diff_preview}</pre>
      {!resolved && (
        <div className="op-approval-actions">
          <button
            type="button"
            className="primary-button"
            disabled={busy}
            onClick={() => onDecide("approved")}
          >
            {busy ? "正在恢复执行…" : "批准并写入工作区"}
          </button>
          <button
            type="button"
            className="op-secondary-button"
            disabled={busy}
            onClick={() => onDecide("rejected")}
          >
            取消写入（仅保留草稿）
          </button>
        </div>
      )}
    </div>
  );
}

export function ChatWorkspace({
  token,
  user,
  onLogout,
  onOpenMemories,
  onOpenMcpSkills,
  onOpenKnowledgeBase,
}: ChatWorkspaceProps) {
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeConversationId, setActiveConversationId] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([welcomeMessage(user)]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [approvingId, setApprovingId] = useState("");
  const [historyOpen, setHistoryOpen] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  useEffect(() => {
    let active = true;
    listConversations(token)
      .then((list) => {
        if (!active) return;
        setConversations(list);
        if (list.length) {
          void selectConversation(list[0].conversation_id);
        }
      })
      .catch((error) => {
        if (error instanceof ApiError && error.status === 401) onLogout();
      });
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  async function selectConversation(conversationId: string) {
    try {
      const detail = await getConversation(token, conversationId);
      setActiveConversationId(detail.conversation.conversation_id);
      if (!detail.messages.length) {
        setMessages([welcomeMessage(user)]);
      } else {
        setMessages(
          detail.messages.map((item) => ({
            id: item.message_id,
            role: item.role,
            content: item.content,
            traces: item.traces,
            agent: item.agent || "offerpilot",
          })),
        );
      }
      setHistoryOpen(false);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) onLogout();
    }
  }

  async function handleNewConversation() {
    if (streaming) return;
    setActiveConversationId("");
    setMessages([welcomeMessage(user)]);
    setHistoryOpen(false);
  }

  async function handleDeleteConversation(conversationId: string) {
    try {
      await deleteConversation(token, conversationId);
      const next = conversations.filter((item) => item.conversation_id !== conversationId);
      setConversations(next);
      if (activeConversationId === conversationId) {
        if (next.length) {
          void selectConversation(next[0].conversation_id);
        } else {
          setActiveConversationId("");
          setMessages([welcomeMessage(user)]);
        }
      }
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) onLogout();
    }
  }

  function applyAgentEvent(assistantId: string, event: AgentEvent) {
    setMessages((current) =>
      current.map((msg) => {
        if (msg.id !== assistantId) return msg;
        if (event.type === "run_meta") {
          return { ...msg, runId: event.run_id || msg.runId };
        }
        if (event.type === "plan_update") {
          return {
            ...msg,
            planSteps: event.steps || msg.planSteps,
            routeMode: event.route_mode || msg.routeMode,
          };
        }
        if (event.type === "skill_activated") {
          return {
            ...msg,
            activeSkillName: event.skill_name || event.skill_id,
            agent: event.skill_id || msg.agent,
          };
        }
        if (event.type === "tool_event" && event.tool_name) {
          const nextTools: ToolEventRecord[] = [
            ...(msg.toolEvents || []),
            {
              tool_name: event.tool_name,
              source: event.source || "mcp",
              status: event.status || "done",
              duration_ms: event.duration_ms || 0,
              security_flagged: event.security_flagged,
              summary: event.summary || "",
            },
          ];
          return { ...msg, toolEvents: nextTools };
        }
        if (event.type === "trace" && event.content) {
          return { ...msg, traces: [...(msg.traces || []), event.content] };
        }
        if (event.type === "approval_required" && event.approval) {
          return {
            ...msg,
            runId: event.run_id || msg.runId,
            pendingApproval: event.approval,
            pending: false,
          };
        }
        if (event.type === "answer_delta") {
          return { ...msg, content: msg.content + event.content };
        }
        if (event.type === "answer_end") {
          return { ...msg, pending: false };
        }
        if (event.type === "error") {
          return {
            ...msg,
            content: msg.content || event.content,
            pending: false,
            error: true,
          };
        }
        return msg;
      }),
    );
  }

  async function sendQuery(rawText: string) {
    const query = rawText.trim();
    if (!query || streaming) return;

    let conversationId = activeConversationId;
    if (!conversationId) {
      try {
        const created = await createConversation(token, query.slice(0, 48));
        conversationId = created.conversation_id;
        setActiveConversationId(conversationId);
        setConversations((current) => [created, ...current]);
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) onLogout();
        return;
      }
    }

    const userMsg: ChatMessage = { id: createId(), role: "user", content: query };
    const assistantId = createId();
    const assistantMsg: ChatMessage = {
      id: assistantId,
      role: "assistant",
      content: "",
      traces: [],
      planSteps: [],
      toolEvents: [],
      agent: "offerpilot",
      pending: true,
    };
    setMessages((current) => [...current, userMsg, assistantMsg]);
    setInput("");
    setStreaming(true);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await streamChat({
        token,
        query,
        conversationId,
        signal: controller.signal,
        onEvent: (event) => {
          if (event.type === "conversation" && event.conversation_id) {
            setActiveConversationId(event.conversation_id);
          } else {
            applyAgentEvent(assistantId, event);
          }
        },
      });
      const updatedList = await listConversations(token);
      setConversations(updatedList);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        onLogout();
      } else if ((error as Error).name !== "AbortError") {
        setMessages((current) =>
          current.map((msg) =>
            msg.id === assistantId
              ? {
                  ...msg,
                  content: msg.content || (error instanceof Error ? error.message : "请求失败"),
                  pending: false,
                  error: true,
                }
              : msg,
          ),
        );
      }
    } finally {
      setStreaming(false);
      abortRef.current = null;
      setMessages((current) =>
        current.map((msg) => (msg.id === assistantId ? { ...msg, pending: false } : msg)),
      );
    }
  }

  async function handleApprovalDecision(
    message: ChatMessage,
    decision: "approved" | "rejected",
  ) {
    if (!message.runId || approvingId) return;
    setApprovingId(message.id);
    setMessages((current) =>
      current.map((item) => (item.id === message.id ? { ...item, content: "", pending: true } : item)),
    );
    try {
      await approveRunStream({
        token,
        runId: message.runId,
        decision,
        onEvent: (event) => applyAgentEvent(message.id, event),
      });
      setMessages((current) =>
        current.map((item) =>
          item.id === message.id
            ? { ...item, approvalResolved: decision, pending: false }
            : item,
        ),
      );
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) onLogout();
    } finally {
      setApprovingId("");
    }
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void sendQuery(input);
    }
  }

  return (
    <div className="workspace-shell">
      <aside className={`sidebar ${historyOpen ? "sidebar--open" : ""}`}>
        <div className="sidebar-top">
          <div className="brand-lockup brand-lockup--light">
            <span className="brand-mark"><DeviceIcon /></span>
            <span>OfferPilot</span>
          </div>
          <button
            type="button"
            className="new-chat-button"
            onClick={() => void handleNewConversation()}
            disabled={streaming}
          >
            <NewChatIcon /> 新建求职任务
          </button>
        </div>

        <div className="sidebar-user-card">
          <span className="user-avatar">{user.display_name.slice(0, 1)}</span>
          <div>
            <strong>{user.display_name}</strong>
            <small>{user.target_role} · {user.role === "admin" ? "主账户" : "只读演示"}</small>
          </div>
        </div>

        <div className="sidebar-section">
          <div className="sidebar-section-header">
            <span>历史求职会话</span>
            <small>{conversations.length}</small>
          </div>
          <div className="conversation-list">
            {conversations.map((item) => (
              <div
                key={item.conversation_id}
                className={`conversation-item ${
                  item.conversation_id === activeConversationId ? "conversation-item--active" : ""
                }`}
              >
                <button
                  type="button"
                  className="conversation-select"
                  onClick={() => void selectConversation(item.conversation_id)}
                >
                  <ChatIcon />
                  <span>{item.title}</span>
                </button>
                <button
                  type="button"
                  className="conversation-delete"
                  aria-label="删除会话"
                  onClick={() => void handleDeleteConversation(item.conversation_id)}
                >
                  <TrashIcon />
                </button>
              </div>
            ))}
          </div>
        </div>

        <div className="sidebar-nav-actions">
          <button type="button" className="sidebar-nav-button" onClick={onOpenMcpSkills}>
            <SparklesIcon /> MCP / Skills 与投递看板
          </button>
          <button type="button" className="sidebar-nav-button" onClick={onOpenMemories}>
            <MemoryIcon /> 记忆与薄弱点复训
          </button>
          {onOpenKnowledgeBase && (
            <button type="button" className="sidebar-nav-button" onClick={onOpenKnowledgeBase}>
              <DatabaseIcon /> 个人资料库运营（RAG）
            </button>
          )}
          <button type="button" className="sidebar-nav-button sidebar-nav-button--logout" onClick={onLogout}>
            <LogoutIcon /> 退出登录
          </button>
        </div>
      </aside>

      <main className="chat-main">
        <header className="chat-header">
          <div className="chat-header-title">
            <button
              type="button"
              className="mobile-menu-button"
              onClick={() => setHistoryOpen((v) => !v)}
            >
              会话
            </button>
            <div>
              <h1>OfferPilot 多智能体编排工作台</h1>
              <p>LangGraph StateGraph · Send 并行扇出 · 双向 MCP · HITL Checkpointer</p>
            </div>
          </div>
          <div className="chat-header-badge">
            <ShieldIcon />
            <span>{user.role === "admin" ? "工作区写入需 Diff 审批" : "演示只读模式"}</span>
          </div>
        </header>

        <section className="chat-messages">
          {messages.map((message) => (
            <article key={message.id} className={`message message--${message.role}`}>
              <div className="message-meta">
                <span>
                  {message.role === "user"
                    ? user.display_name
                    : AGENT_LABELS[message.agent || "offerpilot"] || "OfferPilot"}
                </span>
              </div>
              {message.role === "assistant" && (
                <PlanAndToolPanel
                  planSteps={message.planSteps}
                  toolEvents={message.toolEvents}
                  traces={message.traces}
                  activeSkillName={message.activeSkillName}
                  routeMode={message.routeMode}
                  pending={Boolean(message.pending)}
                />
              )}
              <div className={`message-bubble ${message.error ? "message-bubble--error" : ""}`}>
                {message.content ? (
                  <ReactMarkdown>{message.content}</ReactMarkdown>
                ) : (
                  message.pending && <span className="typing-indicator">正在协同编排与检索证据…</span>
                )}
              </div>
              {message.pendingApproval && (
                <ApprovalCard
                  approval={message.pendingApproval}
                  resolved={message.approvalResolved}
                  busy={approvingId === message.id}
                  onDecide={(decision) => void handleApprovalDecision(message, decision)}
                />
              )}
            </article>
          ))}
          <div ref={endRef} />
        </section>

        <footer className="chat-composer-shell">
          <div className="quick-prompts">
            {QUICK_PROMPTS.map((prompt) => (
              <button
                key={prompt}
                type="button"
                className="quick-prompt-chip"
                disabled={streaming}
                onClick={() => void sendQuery(prompt)}
              >
                {prompt}
              </button>
            ))}
          </div>
          <div className="chat-composer">
            <textarea
              rows={2}
              placeholder="粘贴目标岗位 JD、要求基于源码改写简历，或输入面试复盘笔记…（Enter 发送，Shift+Enter 换行）"
              value={input}
              onChange={(event) => setInput(event.target.value)}
              onKeyDown={handleKeyDown}
              disabled={streaming}
            />
            {streaming ? (
              <button
                type="button"
                className="send-button send-button--stop"
                onClick={() => abortRef.current?.abort()}
              >
                <StopIcon />
              </button>
            ) : (
              <button
                type="button"
                className="send-button"
                disabled={!input.trim()}
                onClick={() => void sendQuery(input)}
              >
                <SendIcon />
              </button>
            )}
          </div>
        </footer>
      </main>
    </div>
  );
}
