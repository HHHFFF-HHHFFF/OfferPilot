import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import ReactMarkdown from "react-markdown";

import {
  ApiError,
  approveRunStream,
  createConversation,
  getConversation,
  getRuntimeSettings,
  streamChat,
} from "../lib/api";
import type {
  AgentEvent,
  ChatMessage,
  ConversationSummary,
  CurrentUser,
  PendingApproval,
  PlanStep,
  ThinkingStep,
  ToolEventRecord,
} from "../types";
import {
  ChevronIcon,
  ClipboardIcon,
  FileTextIcon,
  ImageIcon,
  SendIcon,
  ShieldIcon,
  SparklesIcon,
  StopIcon,
  TargetIcon,
  XIcon,
} from "./Icons";

type ChatWorkspaceProps = {
  token: string;
  user: CurrentUser;
  conversationId: string;
  conversationTitle: string;
  focusNonce: number;
  onConversationCreated: (conversation: ConversationSummary) => void;
  onActivity: () => void;
  onUnauthorized: () => void;
};

const STARTER_CARDS = [
  {
    icon: <TargetIcon />,
    tag: "岗位诊断",
    title: "拆解岗位要求，看清匹配差距",
    desc: "点击填入模板，粘贴你想投递的真实岗位 JD 或链接，输出匹配度与备考重点。",
    template: "请帮我分析以下目标岗位 JD，对比我的简历和知识库找出匹配点与差距：\n\n【在这里粘贴目标岗位 JD 或链接】",
  },
  {
    icon: <FileTextIcon />,
    tag: "简历优化",
    title: "结合真实经历改写，确认后再保存",
    desc: "点击填入模板，说明目标岗位后生成修改对比（Diff），经你批准再另存新版简历。",
    template: "请结合我工作区里的简历和项目资料，针对以下目标岗位改写简历并生成修改对比等待我确认：\n\n【在这里填写目标公司/岗位或核心要求】",
  },
  {
    icon: <ClipboardIcon />,
    tag: "面试复盘",
    title: "整理卡壳问题，自动安排复习",
    desc: "点击填入模板，记录刚面完的失分问题，自动脱敏并记入待复习的薄弱点清单。",
    template: "帮我复盘这场面试并沉淀薄弱点：\n公司与轮次：\n答得不好或卡壳的问题：\n",
  },
];

const AGENT_LABELS: Record<string, string> = {
  offerpilot: "OfferPilot",
  jd_gap_analysis: "岗位匹配诊断",
  code_grounded_resume: "简历定向优化",
  interview_postmortem: "面试复盘总结",
};

function createId(): string {
  return crypto.randomUUID();
}

function renderDiffLines(diff: string) {
  return diff.split("\n").map((line, index) => {
    let cls = "diff-line";
    if (line.startsWith("+") && !line.startsWith("+++")) cls += " diff-line--add";
    else if (line.startsWith("-") && !line.startsWith("---")) cls += " diff-line--del";
    else if (line.startsWith("@@")) cls += " diff-line--hunk";
    return (
      <div key={index} className={cls}>
        {line || " "}
      </div>
    );
  });
}

function formatSeconds(ms: number): string {
  return `${(Math.max(0, ms) / 1000).toFixed(1)}s`;
}

function PlanAndToolPanel({
  thinkingSteps,
  startedAtMs,
  totalElapsedMs,
  planSteps,
  toolEvents,
  traces,
  activeSkillName,
  routeMode,
  pending,
}: {
  thinkingSteps?: ThinkingStep[];
  startedAtMs?: number;
  totalElapsedMs?: number;
  planSteps?: PlanStep[];
  toolEvents?: ToolEventRecord[];
  traces?: string[];
  activeSkillName?: string;
  routeMode?: string;
  pending: boolean;
}) {
  const [expanded, setExpanded] = useState(pending);
  const [liveMs, setLiveMs] = useState(0);

  useEffect(() => {
    setExpanded(pending);
  }, [pending]);

  useEffect(() => {
    if (!pending || !startedAtMs) return;
    setLiveMs(Date.now() - startedAtMs);
    const timer = window.setInterval(() => {
      setLiveMs(Date.now() - startedAtMs);
    }, 100);
    return () => window.clearInterval(timer);
  }, [pending, startedAtMs]);

  const rounds = thinkingSteps?.length || 0;
  const displayMs = pending ? liveMs : totalElapsedMs || thinkingSteps?.[rounds - 1]?.elapsed_ms || 0;
  const hasContent = Boolean(
    rounds ||
      (planSteps && planSteps.length) ||
      (toolEvents && toolEvents.length) ||
      (traces && traces.length),
  );
  if (!hasContent && !pending) return null;

  return (
    <div className={`run-card ${expanded ? "run-card--open" : ""}`}>
      <button type="button" className="run-card__toggle" onClick={() => setExpanded((v) => !v)}>
        <span className="run-card__title">
          <SparklesIcon />
          <span>
            {pending
              ? `思考中 · 第 ${Math.max(1, rounds)} 轮 · ${formatSeconds(displayMs)}`
              : `已完成思考 · 共 ${Math.max(1, rounds)} 轮 · 用时 ${formatSeconds(displayMs)}`}
          </span>
          {activeSkillName && <span className="pill pill--accent">{activeSkillName}</span>}
          {routeMode && <span className="pill pill--neutral">{routeMode}</span>}
        </span>
        <ChevronIcon className="run-card__chevron" />
      </button>

      {expanded && (
        <div className="run-card__body">
          {thinkingSteps && thinkingSteps.length > 0 && (
            <div className="thought-timeline">
              {thinkingSteps.map((step) => (
                <div key={`${step.round}-${step.stage}`} className="thought-item">
                  <span className="thought-item__badge">第 {step.round} 轮</span>
                  <span className="thought-item__text">{step.content}</span>
                  <span className="thought-item__time">{formatSeconds(step.elapsed_ms)}</span>
                </div>
              ))}
            </div>
          )}

          {planSteps && planSteps.length > 0 && (
            <div className="plan-steps">
              {planSteps.map((step, idx) => (
                <div key={step.step_id} className={`plan-step plan-step--${step.status}`}>
                  <span className="plan-step__num">{idx + 1}</span>
                  <span>{step.title}</span>
                </div>
              ))}
            </div>
          )}

          {toolEvents && toolEvents.length > 0 && (
            <div className="tool-pills">
              {toolEvents.map((tool, index) => (
                <div
                  key={`${tool.tool_name}-${index}`}
                  className={`tool-pill tool-pill--${tool.status}`}
                  title={tool.summary}
                >
                  <span className="tool-pill__name">{tool.tool_name}</span>
                  <span className="tool-pill__meta">
                    {tool.source} · {tool.duration_ms}ms
                    {tool.security_flagged ? " · 安全告警" : ""}
                  </span>
                </div>
              ))}
            </div>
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
    <div className="approval-card" role="region" aria-label="人工审批卡片">
      <div className="approval-card__head">
        <div>
          <span className="pill pill--warn">等待人工审批 · LangGraph interrupt()</span>
          <h4>{approval.title}</h4>
          <p className="approval-card__path">
            写入路径：<code>{approval.target_path}</code>（主简历 resume_master.md 保持不变）
          </p>
        </div>
        {resolved && (
          <span className={`pill ${resolved === "approved" ? "pill--ok" : "pill--neutral"}`}>
            {resolved === "approved" ? "已批准落盘" : "已取消写入"}
          </span>
        )}
      </div>

      <div className="diff-box" aria-label="变更预览">
        {renderDiffLines(approval.diff_preview)}
      </div>

      {!resolved && (
        <div className="approval-card__actions">
          <button
            type="button"
            className="btn btn--primary"
            disabled={busy}
            onClick={() => onDecide("approved")}
          >
            {busy ? "正在恢复执行…" : "批准并写入工作区"}
          </button>
          <button
            type="button"
            className="btn btn--secondary"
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
  conversationId,
  conversationTitle,
  focusNonce,
  onConversationCreated,
  onActivity,
  onUnauthorized,
}: ChatWorkspaceProps) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [input, setInput] = useState("");
  const [attachedImages, setAttachedImages] = useState<string[]>([]);
  const [visionEnabled, setVisionEnabled] = useState(true);
  const [streaming, setStreaming] = useState(false);
  const [approvingId, setApprovingId] = useState("");
  const abortRef = useRef<AbortController | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const imageInputRef = useRef<HTMLInputElement>(null);
  // 记录本次会话流内新建的 ID，避免 React StrictMode 重复触发 effect 清空正在流式输出的回复
  const createdInPlaceIdRef = useRef("");

  useEffect(() => {
    getRuntimeSettings(token)
      .then((cfg) => setVisionEnabled(cfg.enable_vision))
      .catch(() => {});
  }, [token]);

  function handleSelectImages(files: FileList | null) {
    if (!files || !files.length) return;
    Array.from(files)
      .slice(0, Math.max(0, 4 - attachedImages.length))
      .forEach((file) => {
        if (!file.type.startsWith("image/")) return;
        const reader = new FileReader();
        reader.onload = () => {
          const dataUrl = String(reader.result || "");
          if (dataUrl) {
            setAttachedImages((current) => [...current.slice(0, 3), dataUrl]);
          }
        };
        reader.readAsDataURL(file);
      });
    if (imageInputRef.current) imageInputRef.current.value = "";
  }

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  useEffect(() => {
    if (focusNonce > 0) {
      textareaRef.current?.focus();
    }
  }, [focusNonce]);

  useEffect(() => {
    if (!conversationId) {
      createdInPlaceIdRef.current = "";
      setMessages([]);
      return;
    }
    if (conversationId === createdInPlaceIdRef.current) {
      return;
    }
    let active = true;
    setLoadingHistory(true);
    getConversation(token, conversationId)
      .then((detail) => {
        if (!active) return;
        setMessages(
          detail.messages.map((item) => ({
            id: item.message_id,
            role: item.role,
            content: item.content,
            traces: item.traces,
            agent: item.agent || "offerpilot",
          })),
        );
      })
      .catch((error) => {
        if (error instanceof ApiError && error.status === 401) onUnauthorized();
      })
      .finally(() => {
        if (active) setLoadingHistory(false);
      });
    return () => {
      active = false;
    };
  }, [conversationId, onUnauthorized, token]);

  function fillTemplate(template: string) {
    setInput(template);
    requestAnimationFrame(() => {
      const el = textareaRef.current;
      if (!el) return;
      autoResize(el);
      el.focus();
      const start = template.indexOf("【");
      const end = template.indexOf("】");
      if (start !== -1 && end > start) {
        el.setSelectionRange(start, end + 1);
      } else {
        el.setSelectionRange(template.length, template.length);
      }
    });
  }

  function autoResize(el: HTMLTextAreaElement) {
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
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
        if (event.type === "thinking_step" && event.content) {
          const nextStep: ThinkingStep = {
            round: event.round || (msg.thinkingSteps?.length || 0) + 1,
            elapsed_ms: event.elapsed_ms || 0,
            stage: event.stage || "step",
            content: event.content,
          };
          return { ...msg, thinkingSteps: [...(msg.thinkingSteps || []), nextStep] };
        }
        if (event.type === "trace" && event.content) {
          return { ...msg, traces: [...(msg.traces || []), event.content] };
        }
        if (event.type === "approval_required" && event.approval) {
          return {
            ...msg,
            runId: event.run_id || msg.runId,
            pendingApproval: event.approval,
            totalElapsedMs: msg.startedAtMs ? Date.now() - msg.startedAtMs : msg.totalElapsedMs,
            pending: false,
          };
        }
        if (event.type === "answer_delta") {
          return { ...msg, content: msg.content + event.content };
        }
        if (event.type === "answer_end") {
          return {
            ...msg,
            routeMode: event.route_mode || msg.routeMode,
            totalElapsedMs:
              event.latency_ms || (msg.startedAtMs ? Date.now() - msg.startedAtMs : msg.totalElapsedMs),
            pending: false,
          };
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

    let activeConvId = conversationId;
    if (!activeConvId) {
      try {
        const created = await createConversation(token, query.slice(0, 48));
        activeConvId = created.conversation_id;
        createdInPlaceIdRef.current = activeConvId;
        onConversationCreated(created);
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) onUnauthorized();
        return;
      }
    }

    const imagesToSend = [...attachedImages];
    const userMsg: ChatMessage = {
      id: createId(),
      role: "user",
      content: query,
      images: imagesToSend,
    };
    const assistantId = createId();
    const assistantMsg: ChatMessage = {
      id: assistantId,
      role: "assistant",
      content: "",
      thinkingSteps: [],
      startedAtMs: Date.now(),
      traces: [],
      planSteps: [],
      toolEvents: [],
      agent: "offerpilot",
      pending: true,
    };
    setMessages((current) => [...current, userMsg, assistantMsg]);
    setInput("");
    setAttachedImages([]);
    if (textareaRef.current) textareaRef.current.style.height = "auto";
    setStreaming(true);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await streamChat({
        token,
        query,
        conversationId: activeConvId,
        images: imagesToSend,
        signal: controller.signal,
        onEvent: (event) => {
          if (event.type !== "conversation") applyAgentEvent(assistantId, event);
        },
      });
      onActivity();
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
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
      current.map((item) =>
        item.id === message.id ? { ...item, content: "", pending: true } : item,
      ),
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
      onActivity();
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) onUnauthorized();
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

  const isEmpty = !loadingHistory && messages.length === 0;

  return (
    <div className="chat-view">
      <header className="chat-bar">
        <div className="chat-bar__left">
          <h1>{conversationTitle || "求职编排工作台"}</h1>
          <span className="chat-bar__sub">
            <span className="dot" /> LangGraph StateGraph · 双向 MCP · HITL 审批
          </span>
        </div>
        <span className={`pill ${user.role === "admin" ? "pill--accent" : "pill--neutral"}`}>
          <ShieldIcon />
          {user.role === "admin" ? "写入需 Diff 审批" : "演示只读模式"}
        </span>
      </header>

      <div className="chat-scroll">
        {loadingHistory ? (
          <div className="chat-empty">
            <span className="spinner" />
            <p>正在加载会话记录…</p>
          </div>
        ) : isEmpty ? (
          <div className="welcome">
            <div className="welcome__hero">
              <span className="welcome__eyebrow">OfferPilot Workspace</span>
              <h2>你好，{user.display_name}</h2>
              <p>今天想推进哪项求职准备？点击下方卡片填入模板，或直接在底部输入框提问。</p>
            </div>

            <div className="starter-grid">
              {STARTER_CARDS.map((card) => (
                <button
                  key={card.title}
                  type="button"
                  className="starter-card"
                  disabled={streaming}
                  onClick={() => fillTemplate(card.template)}
                >
                  <div className="starter-card__top">
                    <span className="starter-card__icon">{card.icon}</span>
                    <span className="pill pill--neutral">{card.tag}</span>
                  </div>
                  <h3>{card.title}</h3>
                  <p>{card.desc}</p>
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="chat-stream">
            {messages.map((message) => (
              <article
                key={message.id}
                className={`msg ${message.role === "user" ? "msg--user" : "msg--assistant"}`}
              >
                {message.role === "assistant" && (
                  <div className="msg__avatar">
                    <SparklesIcon />
                  </div>
                )}

                <div className="msg__body">
                  {message.role === "assistant" && (
                    <div className="msg__label">
                      {AGENT_LABELS[message.agent || "offerpilot"] || "OfferPilot"}
                    </div>
                  )}

                  {message.role === "assistant" && (
                    <PlanAndToolPanel
                      thinkingSteps={message.thinkingSteps}
                      startedAtMs={message.startedAtMs}
                      totalElapsedMs={message.totalElapsedMs}
                      planSteps={message.planSteps}
                      toolEvents={message.toolEvents}
                      traces={message.traces}
                      activeSkillName={message.activeSkillName}
                      routeMode={message.routeMode}
                      pending={Boolean(message.pending)}
                    />
                  )}

                  {message.images && message.images.length > 0 && (
                    <div className="msg-images">
                      {message.images.map((src, idx) => (
                        <img key={idx} src={src} alt={`附件图片 ${idx + 1}`} />
                      ))}
                    </div>
                  )}

                  <div className={`msg__content prose ${message.error ? "msg__content--error" : ""}`}>
                    {message.content ? (
                      <ReactMarkdown>{message.content}</ReactMarkdown>
                    ) : (
                      message.pending && (
                        <div className="dots" aria-label="正在生成">
                          <span /><span /><span />
                        </div>
                      )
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
                </div>
              </article>
            ))}
            <div ref={endRef} />
          </div>
        )}
      </div>

      <footer className="composer-wrap">
        <div className="composer-stack">
          {attachedImages.length > 0 && (
            <div className="image-preview-bar">
              {attachedImages.map((src, idx) => (
                <div key={idx} className="image-thumb">
                  <img src={src} alt={`待发送图片 ${idx + 1}`} />
                  <button
                    type="button"
                    className="image-thumb__remove"
                    aria-label="移除图片"
                    onClick={() =>
                      setAttachedImages((current) => current.filter((_, i) => i !== idx))
                    }
                  >
                    <XIcon />
                  </button>
                </div>
              ))}
            </div>
          )}
          <div className="composer-box">
            {visionEnabled && (
              <label
                className="btn btn--ghost btn--icon"
                title="上传图片（支持 JD 截图、简历排版图等，最多 4 张）"
              >
                <ImageIcon />
                <input
                  ref={imageInputRef}
                  type="file"
                  accept="image/*"
                  multiple
                  hidden
                  disabled={streaming || attachedImages.length >= 4}
                  onChange={(e) => handleSelectImages(e.target.files)}
                />
              </label>
            )}
            <textarea
              ref={textareaRef}
              rows={1}
              placeholder="输入岗位 JD、简历优化需求或面试复盘…（Enter 发送）"
              value={input}
              onChange={(event) => {
                setInput(event.target.value);
                autoResize(event.target);
              }}
              onKeyDown={handleKeyDown}
              disabled={streaming}
            />
            {streaming ? (
              <button
                type="button"
                className="btn btn--secondary btn--icon"
                aria-label="停止生成"
                onClick={() => abortRef.current?.abort()}
              >
                <StopIcon />
              </button>
            ) : (
              <button
                type="button"
                className="btn btn--primary btn--icon"
                aria-label="发送消息"
                disabled={!input.trim()}
                onClick={() => void sendQuery(input)}
              >
                <SendIcon />
              </button>
            )}
          </div>
        </div>
      </footer>
    </div>
  );
}
