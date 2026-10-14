import { useCallback, useEffect, useMemo, useState } from "react";

import { ApiError, deleteMemory, listMemories, updateMemory } from "../lib/api";
import type { CurrentUser, MemoryItem } from "../types";
import {
  ArrowLeftIcon,
  DeviceIcon,
  EditIcon,
  LogoutIcon,
  MemoryIcon,
  ShieldIcon,
  TrashIcon,
} from "./Icons";

type MemoryWorkspaceProps = {
  token: string;
  user: CurrentUser;
  onBack: () => void;
  onLogout: () => void;
};

type MemoryFilter = "all" | "profile" | "weakness";

const TYPE_LABELS: Record<string, string> = {
  profile: "求职画像",
  weakness: "薄弱点复训",
};

function formatTime(value: string | null): string {
  if (!value) return "长期保留";
  return new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date(value));
}

export function MemoryWorkspace({ token, user, onBack, onLogout }: MemoryWorkspaceProps) {
  const [memories, setMemories] = useState<MemoryItem[]>([]);
  const [filter, setFilter] = useState<MemoryFilter>("all");
  const [loading, setLoading] = useState(true);
  const [editingId, setEditingId] = useState("");
  const [draft, setDraft] = useState("");
  const [activeAction, setActiveAction] = useState("");
  const [notice, setNotice] = useState<{ type: "success" | "error"; text: string } | null>(null);

  const handleError = useCallback(
    (error: unknown) => {
      if (error instanceof ApiError && error.status === 401) {
        onLogout();
        return;
      }
      setNotice({
        type: "error",
        text: error instanceof Error ? error.message : "操作失败，请稍后重试。",
      });
    },
    [onLogout],
  );

  const loadMemories = useCallback(async () => {
    try {
      setMemories(await listMemories(token));
    } catch (error) {
      handleError(error);
    } finally {
      setLoading(false);
    }
  }, [handleError, token]);

  useEffect(() => {
    void loadMemories();
  }, [loadMemories]);

  const visibleMemories = useMemo(
    () => memories.filter((memory) => filter === "all" || memory.memory_type === filter),
    [filter, memories],
  );

  async function save(memory: MemoryItem) {
    if (!draft.trim()) return;
    setActiveAction(`save:${memory.memory_id}`);
    try {
      const updated = await updateMemory(token, memory.memory_id, { content: draft.trim() });
      setMemories((current) =>
        current.map((item) => (item.memory_id === updated.memory_id ? updated : item)),
      );
      setEditingId("");
      setNotice({ type: "success", text: "记忆已更新，新版本将在后续对话与 MCP 召回中生效。" });
    } catch (error) {
      handleError(error);
    } finally {
      setActiveAction("");
    }
  }

  async function bumpMastery(memory: MemoryItem) {
    const nextLevel = Math.min(5, memory.mastery_level + 1);
    setActiveAction(`mastery:${memory.memory_id}`);
    try {
      const updated = await updateMemory(token, memory.memory_id, { mastery_level: nextLevel });
      setMemories((current) =>
        current.map((item) => (item.memory_id === updated.memory_id ? updated : item)),
      );
      setNotice({
        type: "success",
        text: `已将「${memory.topic}」掌握度提升至 ${nextLevel}/5，下次复习日期已自动延后。`,
      });
    } catch (error) {
      handleError(error);
    } finally {
      setActiveAction("");
    }
  }

  async function remove(memory: MemoryItem) {
    if (!window.confirm("确认让 OfferPilot 遗忘这条记忆吗？")) return;
    setActiveAction(`delete:${memory.memory_id}`);
    try {
      await deleteMemory(token, memory.memory_id);
      setMemories((current) => current.filter((item) => item.memory_id !== memory.memory_id));
      setNotice({ type: "success", text: "该条记忆已逻辑删除，后续不会再召回。" });
    } catch (error) {
      handleError(error);
    } finally {
      setActiveAction("");
    }
  }

  const profileCount = memories.filter((m) => m.memory_type === "profile").length;
  const weaknessCount = memories.filter((m) => m.memory_type === "weakness").length;

  return (
    <main className="admin-workspace">
      <aside className="admin-sidebar">
        <div className="brand-lockup brand-lockup--light">
          <span className="brand-mark"><DeviceIcon /></span><span>OfferPilot</span>
        </div>
        <div className="admin-identity">
          <span className="user-avatar">{user.display_name.slice(0, 1)}</span>
          <div><strong>{user.display_name}</strong><small>{user.target_role}</small></div>
        </div>
        <nav className="admin-navigation">
          <button type="button" onClick={onBack}><ArrowLeftIcon /> 返回编排工作台</button>
          <button type="button" className="admin-navigation--active"><MemoryIcon /> 记忆与薄弱点</button>
        </nav>
        <div className="admin-security-note">
          <ShieldIcon />
          <div><strong>PII 脱敏与间隔复习</strong><span>自动按掌握度计算下次复习时间并屏蔽敏感信息</span></div>
        </div>
        <button type="button" className="admin-logout" onClick={onLogout}><LogoutIcon /> 退出登录</button>
      </aside>

      <section className="admin-content">
        <header className="admin-header">
          <div>
            <span>SPACED-REPETITION MEMORY</span>
            <h1>求职画像与薄弱点复训</h1>
            <p>管理 OfferPilot 沉淀的个人画像与面试复盘盲区，支持提升掌握度或主动遗忘</p>
          </div>
        </header>

        {notice && <div className={`admin-notice admin-notice--${notice.type}`}>{notice.text}</div>}

        <div className="memory-stats">
          <article><span>有效记忆</span><strong>{memories.length}</strong><small>同时通过 MCP Server 暴露</small></article>
          <article><span>求职画像</span><strong>{profileCount}</strong><small>目标岗位 / 技术栈 / 节奏</small></article>
          <article><span>待复训薄弱点</span><strong>{weaknessCount}</strong><small>按遗忘曲线排序召回</small></article>
        </div>

        <section className="knowledge-panel">
          <div className="memory-toolbar">
            <div><h2>记忆清单</h2><p>薄弱点按掌握度（1~5）自动推算 1/3/7/14/30 天复习周期。</p></div>
            <div className="memory-filters">
              {(["all", "weakness", "profile"] as MemoryFilter[]).map((item) => (
                <button
                  type="button"
                  className={filter === item ? "memory-filter--active" : ""}
                  key={item}
                  onClick={() => setFilter(item)}
                >
                  {item === "all" ? "全部" : TYPE_LABELS[item]}
                </button>
              ))}
            </div>
          </div>

          {loading ? (
            <p className="empty-state">正在加载记忆…</p>
          ) : !visibleMemories.length ? (
            <p className="empty-state">暂无记录。在对话中完成一次面试复盘或说明求职目标后，系统会自动沉淀。</p>
          ) : (
            <div className="memory-list">
              {visibleMemories.map((memory) => {
                const isEditing = editingId === memory.memory_id;
                return (
                  <article className="memory-card" key={memory.memory_id}>
                    <div className="memory-card-meta">
                      <span className={`memory-badge memory-badge--${memory.memory_type}`}>
                        {TYPE_LABELS[memory.memory_type] || memory.memory_type}
                      </span>
                      {memory.topic && <strong>{memory.topic}</strong>}
                      {memory.company_tag && <small>来源：{memory.company_tag}</small>}
                      {memory.memory_type === "weakness" && (
                        <small>
                          掌握度 {memory.mastery_level}/5 · 下次复习：{formatTime(memory.next_review_at)}
                        </small>
                      )}
                      <small>v{memory.version}</small>
                    </div>

                    {isEditing ? (
                      <div className="memory-editor">
                        <textarea
                          rows={3}
                          value={draft}
                          onChange={(event) => setDraft(event.target.value)}
                        />
                        <div className="memory-editor-actions">
                          <button
                            type="button"
                            className="primary-button"
                            disabled={activeAction === `save:${memory.memory_id}`}
                            onClick={() => void save(memory)}
                          >
                            保存修改
                          </button>
                          <button
                            type="button"
                            className="op-secondary-button"
                            onClick={() => setEditingId("")}
                          >
                            取消
                          </button>
                        </div>
                      </div>
                    ) : (
                      <p className="memory-card-content">{memory.content}</p>
                    )}

                    <div className="memory-card-actions">
                      {memory.memory_type === "weakness" && memory.mastery_level < 5 && (
                        <button
                          type="button"
                          className="op-inline-btn"
                          disabled={activeAction === `mastery:${memory.memory_id}`}
                          onClick={() => void bumpMastery(memory)}
                        >
                          掌握度 +1
                        </button>
                      )}
                      <button
                        type="button"
                        className="op-inline-btn"
                        onClick={() => {
                          setEditingId(memory.memory_id);
                          setDraft(memory.content);
                        }}
                      >
                        <EditIcon /> 编辑
                      </button>
                      <button
                        type="button"
                        className="op-inline-btn op-inline-btn--danger"
                        disabled={activeAction === `delete:${memory.memory_id}`}
                        onClick={() => void remove(memory)}
                      >
                        <TrashIcon /> 遗忘
                      </button>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>
      </section>
    </main>
  );
}
