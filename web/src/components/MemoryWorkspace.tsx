import { useCallback, useEffect, useMemo, useState } from "react";

import { ApiError, deleteMemory, listMemories, updateMemory } from "../lib/api";
import type { MemoryItem } from "../types";
import { Notice, PageHeader } from "./AppShell";
import { EditIcon, MemoryIcon, TrashIcon } from "./Icons";

type MemoryWorkspaceProps = {
  token: string;
  onUnauthorized: () => void;
};

type MemoryFilter = "all" | "weakness" | "profile";

const TYPE_LABELS: Record<string, string> = {
  profile: "求职画像",
  weakness: "薄弱点复训",
};

function formatDate(value: string | null): string {
  if (!value) return "长期有效";
  return new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date(value));
}

function MasteryDots({ level }: { level: number }) {
  return (
    <span className="mastery-dots" aria-label={`掌握度 ${level} / 5`}>
      {[1, 2, 3, 4, 5].map((idx) => (
        <i key={idx} className={idx <= level ? "is-filled" : ""} />
      ))}
      <small>{level}/5</small>
    </span>
  );
}

export function MemoryWorkspace({ token, onUnauthorized }: MemoryWorkspaceProps) {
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
        onUnauthorized();
        return;
      }
      setNotice({
        type: "error",
        text: error instanceof Error ? error.message : "操作失败，请稍后重试。",
      });
    },
    [onUnauthorized],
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
    <div className="page">
      <PageHeader
        title="记忆与薄弱点复训"
        description="统一管理求职画像与面试暴露的薄弱点，系统自动按遗忘曲线（1 / 3 / 7 / 14 / 30 天）安排复习优先级。"
      />

      {notice && <Notice type={notice.type} text={notice.text} />}

      <div className="stat-grid stat-grid--3">
        <div className="stat-card">
          <span className="stat-card__label">有效记忆</span>
          <strong className="stat-card__value">{memories.length}</strong>
          <span className="stat-card__hint">同步通过 MCP Server 暴露</span>
        </div>
        <div className="stat-card">
          <span className="stat-card__label">待复训薄弱点</span>
          <strong className="stat-card__value">{weaknessCount}</strong>
          <span className="stat-card__hint">按紧迫度与掌握度排序</span>
        </div>
        <div className="stat-card">
          <span className="stat-card__label">求职画像</span>
          <strong className="stat-card__value">{profileCount}</strong>
          <span className="stat-card__hint">目标方向 / 技术栈 / 节奏</span>
        </div>
      </div>

      <section className="surface">
        <div className="section-head">
          <div>
            <h2>记忆清单</h2>
            <p>所有记忆落库前自动执行 PII 脱敏，可随时编辑、提升掌握度或主动遗忘。</p>
          </div>
          <div className="segmented">
            {(["all", "weakness", "profile"] as MemoryFilter[]).map((item) => (
              <button
                key={item}
                type="button"
                className={filter === item ? "is-active" : ""}
                onClick={() => setFilter(item)}
              >
                {item === "all" ? "全部" : TYPE_LABELS[item]}
              </button>
            ))}
          </div>
        </div>

        {loading ? (
          <div className="empty-box">正在加载记忆…</div>
        ) : !visibleMemories.length ? (
          <div className="empty-box">
            <MemoryIcon />
            <strong>暂无记忆记录</strong>
            <p>在求职工作台完成一次面试复盘，或告诉 OfferPilot 你的目标方向后，记忆会自动沉淀到这里。</p>
          </div>
        ) : (
          <div className="card-stack">
            {visibleMemories.map((memory) => {
              const isEditing = editingId === memory.memory_id;
              return (
                <article className="item-card" key={memory.memory_id}>
                  <div className="item-card__head">
                    <div className="item-card__title-group">
                      <span
                        className={`pill ${
                          memory.memory_type === "weakness" ? "pill--warn" : "pill--accent"
                        }`}
                      >
                        {TYPE_LABELS[memory.memory_type] || memory.memory_type}
                      </span>
                      {memory.topic && <h3>{memory.topic}</h3>}
                      {memory.company_tag && <span className="pill pill--neutral">{memory.company_tag}</span>}
                      <span className="mono-sub">v{memory.version}</span>
                    </div>

                    {memory.memory_type === "weakness" && (
                      <div className="item-card__controls">
                        <MasteryDots level={memory.mastery_level} />
                        <span className="mono-sub">下次复习：{formatDate(memory.next_review_at)}</span>
                      </div>
                    )}
                  </div>

                  {isEditing ? (
                    <div className="inline-editor">
                      <textarea
                        className="textarea"
                        rows={3}
                        value={draft}
                        onChange={(event) => setDraft(event.target.value)}
                      />
                      <div className="form-actions">
                        <button
                          type="button"
                          className="btn btn--primary btn--sm"
                          disabled={activeAction === `save:${memory.memory_id}`}
                          onClick={() => void save(memory)}
                        >
                          保存修改
                        </button>
                        <button
                          type="button"
                          className="btn btn--secondary btn--sm"
                          onClick={() => setEditingId("")}
                        >
                          取消
                        </button>
                      </div>
                    </div>
                  ) : (
                    <p className="item-card__desc">{memory.content}</p>
                  )}

                  <div className="item-card__foot">
                    {memory.memory_type === "weakness" && memory.mastery_level < 5 && (
                      <button
                        type="button"
                        className="btn btn--secondary btn--sm"
                        disabled={activeAction === `mastery:${memory.memory_id}`}
                        onClick={() => void bumpMastery(memory)}
                      >
                        掌握度 +1
                      </button>
                    )}
                    <button
                      type="button"
                      className="btn btn--ghost btn--sm"
                      onClick={() => {
                        setEditingId(memory.memory_id);
                        setDraft(memory.content);
                      }}
                    >
                      <EditIcon /> 编辑
                    </button>
                    <button
                      type="button"
                      className="btn btn--ghost btn--danger btn--sm"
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
    </div>
  );
}
