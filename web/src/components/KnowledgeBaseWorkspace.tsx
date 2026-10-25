import { Fragment, useCallback, useEffect, useRef, useState } from "react";

import {
  ApiError,
  listKnowledgeChunks,
  listKnowledgeDocuments,
  removeKnowledgeDocument,
  retryKnowledgeChunk,
  retryKnowledgeDocument,
  synchronizeKnowledgeDocuments,
  uploadKnowledgeDocument,
} from "../lib/api";
import type { KnowledgeChunk, KnowledgeDocument } from "../types";
import { Notice, PageHeader } from "./AppShell";
import { DatabaseIcon, RefreshIcon, TrashIcon, UploadIcon } from "./Icons";

type KnowledgeBaseWorkspaceProps = {
  token: string;
  onUnauthorized: () => void;
};

const STATUS_META: Record<string, { label: string; tone: string }> = {
  indexed: { label: "已入库", tone: "ok" },
  indexing: { label: "入库中", tone: "accent" },
  partial: { label: "部分成功", tone: "warn" },
  failed: { label: "入库失败", tone: "danger" },
  blocked: { label: "安全拦截", tone: "danger" },
  removed: { label: "已移除", tone: "neutral" },
  pending: { label: "待处理", tone: "neutral" },
};

function formatTime(value: string): string {
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(value));
}

export function KnowledgeBaseWorkspace({ token, onUnauthorized }: KnowledgeBaseWorkspaceProps) {
  const [documents, setDocuments] = useState<KnowledgeDocument[]>([]);
  const [loading, setLoading] = useState(true);
  const [activeAction, setActiveAction] = useState("");
  const [notice, setNotice] = useState<{ type: "success" | "error"; text: string } | null>(null);
  const [expandedDocumentId, setExpandedDocumentId] = useState<string | null>(null);
  const [chunksByDocument, setChunksByDocument] = useState<Record<string, KnowledgeChunk[]>>({});
  const fileInputRef = useRef<HTMLInputElement>(null);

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

  const loadDocuments = useCallback(async () => {
    try {
      setDocuments(await listKnowledgeDocuments(token));
    } catch (error) {
      handleError(error);
    } finally {
      setLoading(false);
    }
  }, [handleError, token]);

  useEffect(() => {
    void loadDocuments();
  }, [loadDocuments]);

  async function synchronize() {
    setActiveAction("sync");
    setNotice(null);
    try {
      const result = await synchronizeKnowledgeDocuments(token);
      setDocuments(result);
      setNotice({ type: "success", text: `同步完成，已接管 ${result.length} 个知识文件。` });
    } catch (error) {
      handleError(error);
    } finally {
      setActiveAction("");
    }
  }

  async function upload(file: File | undefined) {
    if (!file) return;
    setActiveAction("upload");
    setNotice(null);
    try {
      const result = await uploadKnowledgeDocument(token, file);
      await loadDocuments();
      setNotice({
        type: result.status === "indexed" ? "success" : "error",
        text:
          result.status === "indexed"
            ? `${result.filename} 已安全入库，共 ${result.chunk_count} 个片段。`
            : result.failure_reason || `${result.filename} 未能完成入库。`,
      });
    } catch (error) {
      handleError(error);
    } finally {
      setActiveAction("");
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  async function retry(document: KnowledgeDocument) {
    setActiveAction(`retry:${document.document_id}`);
    setNotice(null);
    try {
      const updated = await retryKnowledgeDocument(token, document.document_id);
      setDocuments((current) =>
        current.map((item) => (item.document_id === updated.document_id ? updated : item)),
      );
      setNotice({
        type: updated.status === "indexed" ? "success" : "error",
        text:
          updated.status === "indexed"
            ? `${updated.filename} 已重新入库。`
            : updated.failure_reason || "重新入库失败。",
      });
    } catch (error) {
      handleError(error);
    } finally {
      setActiveAction("");
    }
  }

  async function toggleChunks(documentId: string) {
    if (expandedDocumentId === documentId) {
      setExpandedDocumentId(null);
      return;
    }
    setExpandedDocumentId(documentId);
    if (chunksByDocument[documentId]) return;
    setActiveAction(`chunks:${documentId}`);
    try {
      const chunks = await listKnowledgeChunks(token, documentId);
      setChunksByDocument((current) => ({ ...current, [documentId]: chunks }));
    } catch (error) {
      handleError(error);
    } finally {
      setActiveAction("");
    }
  }

  async function retryChunk(documentId: string, chunk: KnowledgeChunk) {
    setActiveAction(`chunk:${chunk.chunk_id}`);
    setNotice(null);
    try {
      const updated = await retryKnowledgeChunk(token, chunk.chunk_id);
      setChunksByDocument((current) => ({
        ...current,
        [documentId]: (current[documentId] || []).map((item) =>
          item.chunk_id === updated.chunk_id ? updated : item,
        ),
      }));
      await loadDocuments();
      setNotice({ type: "success", text: `片段 #${chunk.chunk_order + 1} 已重新入库。` });
    } catch (error) {
      handleError(error);
    } finally {
      setActiveAction("");
    }
  }

  async function remove(document: KnowledgeDocument) {
    if (!window.confirm(`确认从向量索引移除“${document.filename}”吗？原始文件会保留。`)) return;
    setActiveAction(`remove:${document.document_id}`);
    setNotice(null);
    try {
      await removeKnowledgeDocument(token, document.document_id);
      await loadDocuments();
      setNotice({ type: "success", text: `${document.filename} 已从向量索引移除。` });
    } catch (error) {
      handleError(error);
    } finally {
      setActiveAction("");
    }
  }

  const indexedCount = documents.filter((d) => d.status === "indexed").length;
  const blockedCount = documents.filter((d) => d.status === "blocked").length;
  const chunkCount = documents.reduce((total, d) => total + d.chunk_count, 0);

  return (
    <div className="page">
      <PageHeader
        title="个人资料库（Hybrid RAG）"
        description="管理八股笔记、面经与项目文档的安全扫描、Chunk 级幂等入库与失败片段修复。"
        actions={
          <>
            <button
              type="button"
              className="btn btn--secondary"
              onClick={() => void synchronize()}
              disabled={Boolean(activeAction)}
            >
              <RefreshIcon /> {activeAction === "sync" ? "正在同步…" : "同步本地目录"}
            </button>
            <label className={`btn btn--primary ${activeAction ? "is-disabled" : ""}`}>
              <UploadIcon /> {activeAction === "upload" ? "正在入库…" : "上传 MD / TXT / PDF"}
              <input
                ref={fileInputRef}
                type="file"
                hidden
                accept=".txt,.md,.pdf"
                disabled={Boolean(activeAction)}
                onChange={(event) => void upload(event.target.files?.[0])}
              />
            </label>
          </>
        }
      />

      {notice && <Notice type={notice.type} text={notice.text} />}

      <div className="stat-grid stat-grid--4">
        <div className="stat-card">
          <span className="stat-card__label">知识文件</span>
          <strong className="stat-card__value">{documents.length}</strong>
          <span className="stat-card__hint">已登记资料总数</span>
        </div>
        <div className="stat-card">
          <span className="stat-card__label">正常索引</span>
          <strong className="stat-card__value">{indexedCount}</strong>
          <span className="stat-card__hint">参与向量 + BM25 混合召回</span>
        </div>
        <div className="stat-card">
          <span className="stat-card__label">知识片段</span>
          <strong className="stat-card__value">{chunkCount}</strong>
          <span className="stat-card__hint">Chunk 级 SHA-256 去重</span>
        </div>
        <div className="stat-card">
          <span className="stat-card__label">安全拦截</span>
          <strong className="stat-card__value">{blockedCount}</strong>
          <span className="stat-card__hint">提示注入扫描拦截</span>
        </div>
      </div>

      <section className="surface">
        <div className="section-head">
          <div>
            <h2>文档索引状态</h2>
            <p>支持 Markdown / TXT / PDF，单文件最大 10 MB。</p>
          </div>
          <button
            type="button"
            className="btn btn--ghost btn--icon"
            onClick={() => void loadDocuments()}
            disabled={loading || Boolean(activeAction)}
            aria-label="刷新列表"
            title="刷新列表"
          >
            <RefreshIcon />
          </button>
        </div>

        {loading ? (
          <div className="empty-box">正在读取知识库状态…</div>
        ) : !documents.length ? (
          <div className="empty-box">
            <DatabaseIcon />
            <strong>尚未接管知识文件</strong>
            <p>
              点击右上角「同步本地目录」接管 <code>data/knowledge_base/</code>，或直接上传新文档。
            </p>
          </div>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>文件名</th>
                  <th>状态</th>
                  <th>片段数</th>
                  <th>安全风险</th>
                  <th>更新时间</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {documents.map((doc) => {
                  const statusInfo = STATUS_META[doc.status] || {
                    label: doc.status,
                    tone: "neutral",
                  };
                  return (
                    <Fragment key={doc.document_id}>
                      <tr>
                        <td>
                          <strong className="table-primary">{doc.filename}</strong>
                          {doc.failure_reason && (
                            <div className="table-err">{doc.failure_reason}</div>
                          )}
                        </td>
                        <td>
                          <span className={`pill pill--${statusInfo.tone}`}>
                            {statusInfo.label}
                          </span>
                        </td>
                        <td>{doc.chunk_count}</td>
                        <td>{doc.risk_level === "none" ? "正常" : doc.risk_level}</td>
                        <td className="mono-sub">{formatTime(doc.updated_at)}</td>
                        <td>
                          <div className="table-actions">
                            <button
                              type="button"
                              className="btn btn--secondary btn--sm"
                              onClick={() => void toggleChunks(doc.document_id)}
                              disabled={Boolean(activeAction)}
                            >
                              {expandedDocumentId === doc.document_id ? "收起片段" : "查看片段"}
                            </button>
                            <button
                              type="button"
                              className="btn btn--ghost btn--sm"
                              onClick={() => void retry(doc)}
                              disabled={Boolean(activeAction)}
                            >
                              <RefreshIcon /> 重建
                            </button>
                            <button
                              type="button"
                              className="btn btn--ghost btn--danger btn--sm"
                              onClick={() => void remove(doc)}
                              disabled={Boolean(activeAction) || doc.status === "removed"}
                            >
                              <TrashIcon /> 移除
                            </button>
                          </div>
                        </td>
                      </tr>

                      {expandedDocumentId === doc.document_id && (
                        <tr className="chunk-row">
                          <td colSpan={6}>
                            {activeAction === `chunks:${doc.document_id}` ? (
                              <div className="empty-box">正在读取片段…</div>
                            ) : (
                              <div className="chunk-grid">
                                {(chunksByDocument[doc.document_id] || []).map((chunk) => {
                                  const chunkStatus = STATUS_META[chunk.status] || {
                                    label: chunk.status,
                                    tone: "neutral",
                                  };
                                  return (
                                    <article
                                      className="chunk-item"
                                      key={`${chunk.chunk_id}:${chunk.chunk_order}`}
                                    >
                                      <div className="chunk-item__head">
                                        <strong>片段 #{chunk.chunk_order + 1}</strong>
                                        <span className={`pill pill--${chunkStatus.tone}`}>
                                          {chunkStatus.label}
                                        </span>
                                      </div>
                                      <p>{chunk.content}</p>
                                      <div className="chunk-item__meta">
                                        <span>Hash {chunk.content_hash.slice(0, 12)}</span>
                                        <span>重试 {chunk.retry_count} 次</span>
                                        {chunk.page !== null && <span>第 {chunk.page + 1} 页</span>}
                                      </div>
                                      {chunk.failure_reason && (
                                        <div className="table-err">{chunk.failure_reason}</div>
                                      )}
                                      {chunk.status !== "indexed" && (
                                        <button
                                          type="button"
                                          className="btn btn--secondary btn--sm"
                                          onClick={() => void retryChunk(doc.document_id, chunk)}
                                          disabled={Boolean(activeAction)}
                                        >
                                          <RefreshIcon /> 重试此片段
                                        </button>
                                      )}
                                    </article>
                                  );
                                })}
                              </div>
                            )}
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
