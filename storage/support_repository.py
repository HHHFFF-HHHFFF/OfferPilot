"""用于保存知识库运营状态、求职投递、简历版本与 Agent 运行 Trace 的 SQLite 仓储。"""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from utils.config_handler import agent_config
from utils.path_tool import get_abs_path
from utils.text_tokenizer import build_fts_query, tokenize_search_text


@dataclass(frozen=True)
class KnowledgeDocument:
    document_id: str
    source_path: str
    filename: str
    content_hash: str
    status: str
    chunk_count: int
    risk_level: str
    failure_reason: str | None
    created_at: str
    updated_at: str
    category: str = "general"


@dataclass(frozen=True)
class KnowledgeChunk:
    chunk_id: str
    content_hash: str
    content: str
    vector_id: str
    embedding_model: str
    status: str
    failure_reason: str | None
    retry_count: int
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class KeywordChunkHit:
    chunk_id: str
    content: str
    source_path: str
    source_name: str
    document_id: str
    chunk_order: int
    page: int | None
    score: float


@dataclass(frozen=True)
class CareerUser:
    user_id: str
    display_name: str
    target_role: str


# 兼容旧名称引用
SupportUser = CareerUser


@dataclass(frozen=True)
class JobApplication:
    application_id: str
    user_id: str
    company: str
    role: str
    jd_url: str
    jd_summary: str
    stage: str
    resume_version_id: str | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class ResumeVersion:
    version_id: str
    user_id: str
    title: str
    file_path: str
    target_application_id: str | None
    diff_summary: str
    created_at: str


@dataclass(frozen=True)
class AgentRunTrace:
    run_id: str
    trace_id: str
    user_id: str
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


class SupportRepository:
    """持久化知识库入库状态、求职业务数据与 Agent 可观测性 Trace。"""

    def __init__(self, database_path: str | Path | None = None):
        default_db = agent_config.get("database_path", "data/offerpilot.db")
        self.database_path = Path(database_path or get_abs_path(default_db))
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS knowledge_documents (
                    document_id TEXT PRIMARY KEY,
                    source_path TEXT NOT NULL UNIQUE,
                    filename TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    status TEXT NOT NULL,
                    chunk_count INTEGER NOT NULL DEFAULT 0,
                    risk_level TEXT NOT NULL DEFAULT 'none',
                    failure_reason TEXT,
                    category TEXT NOT NULL DEFAULT 'general',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            self._ensure_column(
                connection, "knowledge_documents", "category", "TEXT NOT NULL DEFAULT 'general'"
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS knowledge_chunks (
                    chunk_id TEXT PRIMARY KEY,
                    content_hash TEXT NOT NULL,
                    content TEXT NOT NULL,
                    vector_id TEXT NOT NULL UNIQUE,
                    embedding_model TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    failure_reason TEXT,
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS document_chunk_links (
                    document_id TEXT NOT NULL,
                    chunk_id TEXT NOT NULL,
                    chunk_order INTEGER NOT NULL,
                    page INTEGER,
                    source_path TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    PRIMARY KEY(document_id, chunk_order),
                    FOREIGN KEY(document_id) REFERENCES knowledge_documents(document_id),
                    FOREIGN KEY(chunk_id) REFERENCES knowledge_chunks(chunk_id)
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_document_chunk_links_chunk
                ON document_chunk_links(chunk_id)
                """
            )
            connection.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_chunks_fts USING fts5(
                    chunk_id UNINDEXED,
                    tokens,
                    content,
                    tokenize = 'unicode61'
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    target_role TEXT NOT NULL DEFAULT 'AI 应用开发工程师'
                )
                """
            )
            self._ensure_column(
                connection, "users", "target_role", "TEXT NOT NULL DEFAULT 'AI 应用开发工程师'"
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS applications (
                    application_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    company TEXT NOT NULL,
                    role TEXT NOT NULL,
                    jd_url TEXT NOT NULL DEFAULT '',
                    jd_summary TEXT NOT NULL DEFAULT '',
                    stage TEXT NOT NULL DEFAULT 'preparing',
                    resume_version_id TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(user_id) REFERENCES users(user_id)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS resume_versions (
                    version_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    target_application_id TEXT,
                    diff_summary TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(user_id) REFERENCES users(user_id)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS agent_run_traces (
                    run_id TEXT PRIMARY KEY,
                    trace_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    conversation_id TEXT,
                    route_mode TEXT NOT NULL,
                    active_skill_id TEXT,
                    step_count INTEGER NOT NULL DEFAULT 0,
                    tool_calls_json TEXT NOT NULL DEFAULT '[]',
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    latency_ms INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'completed',
                    created_at TEXT NOT NULL
                )
                """
            )

    @staticmethod
    def _ensure_column(
        connection: sqlite3.Connection,
        table_name: str,
        column_name: str,
        declaration: str,
    ) -> None:
        columns = {
            row["name"]
            for row in connection.execute(f"PRAGMA table_info({table_name})").fetchall()
        }
        if column_name not in columns:
            connection.execute(
                f"ALTER TABLE {table_name} ADD COLUMN {column_name} {declaration}"
            )

    # ---------- 知识库状态与 FTS5 索引（复用原混合 RAG 能力） ----------

    def get_knowledge_document(self, document_id: str) -> KnowledgeDocument | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM knowledge_documents WHERE document_id = ?", (document_id,)
            ).fetchone()
        return self._row_to_document(row)

    def get_knowledge_document_by_source(self, source_path: str | Path) -> KnowledgeDocument | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM knowledge_documents WHERE source_path = ?",
                (str(Path(source_path).resolve()),),
            ).fetchone()
        return self._row_to_document(row)

    def list_knowledge_documents(self) -> list[KnowledgeDocument]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM knowledge_documents ORDER BY updated_at DESC, filename ASC"
            ).fetchall()
        return [self._row_to_document(row) for row in rows]

    def save_knowledge_document(
        self,
        *,
        document_id: str,
        source_path: str | Path,
        filename: str,
        content_hash: str,
        status: str,
        chunk_count: int = 0,
        risk_level: str = "none",
        failure_reason: str | None = None,
        category: str = "general",
    ) -> KnowledgeDocument:
        now = datetime.now(timezone.utc).isoformat()
        resolved_source = str(Path(source_path).resolve())
        with self._connect() as connection:
            existing = connection.execute(
                "SELECT created_at FROM knowledge_documents WHERE source_path = ?",
                (resolved_source,),
            ).fetchone()
            created_at = existing["created_at"] if existing else now
            connection.execute(
                """
                INSERT INTO knowledge_documents (
                    document_id, source_path, filename, content_hash, status, chunk_count,
                    risk_level, failure_reason, category, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_path) DO UPDATE SET
                    document_id = excluded.document_id,
                    filename = excluded.filename,
                    content_hash = excluded.content_hash,
                    status = excluded.status,
                    chunk_count = excluded.chunk_count,
                    risk_level = excluded.risk_level,
                    failure_reason = excluded.failure_reason,
                    category = excluded.category,
                    updated_at = excluded.updated_at
                """,
                (
                    document_id,
                    resolved_source,
                    filename,
                    content_hash,
                    status,
                    chunk_count,
                    risk_level,
                    failure_reason,
                    category,
                    created_at,
                    now,
                ),
            )
        document = self.get_knowledge_document_by_source(resolved_source)
        if document is None:
            raise RuntimeError("知识库文档状态写入失败")
        return document

    def delete_knowledge_document(self, document_id: str) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM knowledge_documents WHERE document_id = ?", (document_id,))

    def list_document_chunks(self, document_id: str) -> list[KnowledgeChunk]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT c.* FROM knowledge_chunks AS c
                JOIN document_chunk_links AS l ON l.chunk_id = c.chunk_id
                WHERE l.document_id = ? ORDER BY l.chunk_order
                """,
                (document_id,),
            ).fetchall()
        return [KnowledgeChunk(**dict(row)) for row in rows]

    def list_document_chunk_details(self, document_id: str) -> list[dict[str, object]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT c.chunk_id, c.content_hash, c.content, c.vector_id,
                       c.embedding_model, c.status, c.failure_reason,
                       c.retry_count, c.created_at, c.updated_at,
                       l.chunk_order, l.page, l.source_name
                FROM knowledge_chunks AS c
                JOIN document_chunk_links AS l ON l.chunk_id = c.chunk_id
                WHERE l.document_id = ? ORDER BY l.chunk_order
                """,
                (document_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_chunks(self, chunk_ids: list[str]) -> dict[str, KnowledgeChunk]:
        if not chunk_ids:
            return {}
        placeholders = ",".join("?" for _ in chunk_ids)
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM knowledge_chunks WHERE chunk_id IN ({placeholders})",
                chunk_ids,
            ).fetchall()
        return {row["chunk_id"]: KnowledgeChunk(**dict(row)) for row in rows}

    def stage_document_chunks(
        self,
        document_id: str,
        chunks: list[dict[str, object]],
    ) -> list[str]:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            old_chunk_ids = {
                row["chunk_id"]
                for row in connection.execute(
                    "SELECT chunk_id FROM document_chunk_links WHERE document_id = ?",
                    (document_id,),
                ).fetchall()
            }
            connection.execute(
                "DELETE FROM document_chunk_links WHERE document_id = ?",
                (document_id,),
            )
            for chunk in chunks:
                existing = connection.execute(
                    "SELECT rowid, status, embedding_model FROM knowledge_chunks WHERE chunk_id = ?",
                    (chunk["chunk_id"],),
                ).fetchone()
                status = (
                    existing["status"]
                    if existing and existing["embedding_model"] == chunk["embedding_model"]
                    else "pending"
                )
                connection.execute(
                    """
                    INSERT INTO knowledge_chunks(
                        chunk_id, content_hash, content, vector_id, embedding_model,
                        status, failure_reason, retry_count, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, NULL, 0, ?, ?)
                    ON CONFLICT(chunk_id) DO UPDATE SET
                        content_hash = excluded.content_hash,
                        content = excluded.content,
                        vector_id = excluded.vector_id,
                        embedding_model = excluded.embedding_model,
                        status = ?,
                        failure_reason = CASE WHEN ? = 'pending' THEN NULL ELSE failure_reason END,
                        updated_at = excluded.updated_at
                    """,
                    (
                        chunk["chunk_id"],
                        chunk["content_hash"],
                        chunk["content"],
                        chunk["vector_id"],
                        chunk["embedding_model"],
                        status,
                        now,
                        now,
                        status,
                        status,
                    ),
                )
                row = connection.execute(
                    "SELECT rowid FROM knowledge_chunks WHERE chunk_id = ?",
                    (chunk["chunk_id"],),
                ).fetchone()
                if row is not None:
                    connection.execute(
                        "DELETE FROM knowledge_chunks_fts WHERE rowid = ?",
                        (row["rowid"],),
                    )
                    connection.execute(
                        """
                        INSERT INTO knowledge_chunks_fts(rowid, chunk_id, tokens, content)
                        VALUES (?, ?, ?, ?)
                        """,
                        (
                            row["rowid"],
                            chunk["chunk_id"],
                            " ".join(tokenize_search_text(str(chunk["content"]))),
                            chunk["content"],
                        ),
                    )
                connection.execute(
                    """
                    INSERT INTO document_chunk_links(
                        document_id, chunk_id, chunk_order, page, source_path, source_name
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        document_id,
                        chunk["chunk_id"],
                        chunk["chunk_order"],
                        chunk["page"],
                        str(Path(str(chunk["source_path"])).resolve()),
                        chunk["source_name"],
                    ),
                )

            current_chunk_ids = {str(chunk["chunk_id"]) for chunk in chunks}
            orphan_vector_ids: list[str] = []
            for removed_chunk_id in old_chunk_ids - current_chunk_ids:
                ref_count = connection.execute(
                    "SELECT COUNT(*) FROM document_chunk_links WHERE chunk_id = ?",
                    (removed_chunk_id,),
                ).fetchone()[0]
                if ref_count:
                    continue
                row = connection.execute(
                    "SELECT rowid, vector_id FROM knowledge_chunks WHERE chunk_id = ?",
                    (removed_chunk_id,),
                ).fetchone()
                if row:
                    orphan_vector_ids.append(row["vector_id"])
                    connection.execute(
                        "DELETE FROM knowledge_chunks_fts WHERE rowid = ?",
                        (row["rowid"],),
                    )
                    connection.execute(
                        "DELETE FROM knowledge_chunks WHERE chunk_id = ?",
                        (removed_chunk_id,),
                    )
        return orphan_vector_ids

    def mark_chunks_indexed(self, chunk_ids: list[str]) -> None:
        if not chunk_ids:
            return
        now = datetime.now(timezone.utc).isoformat()
        placeholders = ",".join("?" for _ in chunk_ids)
        with self._connect() as connection:
            connection.execute(
                f"""
                UPDATE knowledge_chunks
                SET status = 'indexed', failure_reason = NULL, updated_at = ?
                WHERE chunk_id IN ({placeholders})
                """,
                [now, *chunk_ids],
            )

    def mark_chunks_failed(self, chunk_ids: list[str], reason: str) -> None:
        if not chunk_ids:
            return
        now = datetime.now(timezone.utc).isoformat()
        placeholders = ",".join("?" for _ in chunk_ids)
        with self._connect() as connection:
            connection.execute(
                f"""
                UPDATE knowledge_chunks
                SET status = 'failed', failure_reason = ?,
                    retry_count = retry_count + 1, updated_at = ?
                WHERE chunk_id IN ({placeholders})
                """,
                [reason, now, *chunk_ids],
            )

    def unlink_document_chunks(self, document_id: str) -> list[str]:
        with self._connect() as connection:
            chunk_ids = [
                row["chunk_id"]
                for row in connection.execute(
                    "SELECT chunk_id FROM document_chunk_links WHERE document_id = ?",
                    (document_id,),
                ).fetchall()
            ]
            connection.execute(
                "DELETE FROM document_chunk_links WHERE document_id = ?",
                (document_id,),
            )
            vector_ids: list[str] = []
            for chunk_id in chunk_ids:
                if connection.execute(
                    "SELECT COUNT(*) FROM document_chunk_links WHERE chunk_id = ?",
                    (chunk_id,),
                ).fetchone()[0]:
                    continue
                row = connection.execute(
                    "SELECT rowid, vector_id FROM knowledge_chunks WHERE chunk_id = ?",
                    (chunk_id,),
                ).fetchone()
                if row:
                    vector_ids.append(row["vector_id"])
                    connection.execute(
                        "DELETE FROM knowledge_chunks_fts WHERE rowid = ?",
                        (row["rowid"],),
                    )
                    connection.execute(
                        "DELETE FROM knowledge_chunks WHERE chunk_id = ?",
                        (chunk_id,),
                    )
        return vector_ids

    def search_knowledge_chunks(self, query: str, limit: int = 20) -> list[KeywordChunkHit]:
        fts_query = build_fts_query(query)
        if not fts_query:
            return []
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT c.chunk_id, c.content, l.source_path, l.source_name,
                       l.document_id, l.chunk_order, l.page,
                       -bm25(knowledge_chunks_fts, 0.0, 1.0, 0.2) AS score
                FROM knowledge_chunks_fts
                JOIN knowledge_chunks AS c ON c.rowid = knowledge_chunks_fts.rowid
                JOIN document_chunk_links AS l ON l.chunk_id = c.chunk_id
                WHERE knowledge_chunks_fts MATCH ? AND c.status = 'indexed'
                ORDER BY bm25(knowledge_chunks_fts, 0.0, 1.0, 0.2)
                LIMIT ?
                """,
                (fts_query, max(0, limit)),
            ).fetchall()
        return [KeywordChunkHit(**dict(row)) for row in rows]

    def get_chunk_sources(self, chunk_id: str) -> list[dict[str, object]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT document_id, source_path, source_name, chunk_order, page
                FROM document_chunk_links WHERE chunk_id = ? ORDER BY source_name, chunk_order
                """,
                (chunk_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    # ---------- 求职用户、投递看板、简历版本与 Trace ----------

    def seed_business_data(self, seed_path: str | Path | None = None) -> dict[str, str]:
        """仅在用户表为空时导入 OfferPilot 默认账户与示例投递记录，返回用户默认角色映射。"""
        resolved_path = Path(
            seed_path or get_abs_path(agent_config.get("seed_users_path", "data/seed_users.json"))
        )
        if not resolved_path.exists():
            return {}

        payload = json.loads(resolved_path.read_text(encoding="utf-8"))
        role_hints = {
            str(user["user_id"]): str(user.get("role", "member"))
            for user in payload.get("users", [])
        }
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            existing_count = connection.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            if existing_count:
                return role_hints
            for user in payload.get("users", []):
                connection.execute(
                    """
                    INSERT OR IGNORE INTO users(user_id, display_name, target_role)
                    VALUES (?, ?, ?)
                    """,
                    (
                        user["user_id"],
                        user["display_name"],
                        user.get("target_role", "AI 应用开发工程师"),
                    ),
                )
            for app_item in payload.get("applications", []):
                connection.execute(
                    """
                    INSERT OR IGNORE INTO applications(
                        application_id, user_id, company, role, jd_url, jd_summary,
                        stage, resume_version_id, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        app_item.get("application_id") or uuid.uuid4().hex,
                        app_item["user_id"],
                        app_item["company"],
                        app_item["role"],
                        app_item.get("jd_url", ""),
                        app_item.get("jd_summary", ""),
                        app_item.get("stage", "preparing"),
                        app_item.get("resume_version_id"),
                        now,
                        now,
                    ),
                )
        return role_hints

    def list_users(self) -> list[CareerUser]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT user_id, display_name, target_role FROM users ORDER BY user_id"
            ).fetchall()
        return [CareerUser(**dict(row)) for row in rows]

    def get_user(self, user_id: str) -> CareerUser | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT user_id, display_name, target_role FROM users WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        return CareerUser(**dict(row)) if row else None

    def upsert_user(
        self,
        user_id: str,
        display_name: str,
        target_role: str = "AI 应用开发工程师",
    ) -> CareerUser:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO users(user_id, display_name, target_role)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    display_name = excluded.display_name,
                    target_role = excluded.target_role
                """,
                (user_id, display_name, target_role),
            )
        return CareerUser(user_id=user_id, display_name=display_name, target_role=target_role)

    def list_applications(self, user_id: str, stage: str | None = None) -> list[JobApplication]:
        clauses = ["user_id = ?"]
        params: list[Any] = [user_id]
        if stage:
            clauses.append("stage = ?")
            params.append(stage)
        with self._connect() as connection:
            rows = connection.execute(
                f"""
                SELECT * FROM applications
                WHERE {' AND '.join(clauses)}
                ORDER BY updated_at DESC
                """,
                params,
            ).fetchall()
        return [JobApplication(**dict(row)) for row in rows]

    def create_application(
        self,
        user_id: str,
        *,
        company: str,
        role: str,
        jd_url: str = "",
        jd_summary: str = "",
        stage: str = "preparing",
        resume_version_id: str | None = None,
    ) -> JobApplication:
        application_id = uuid.uuid4().hex
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO applications(
                    application_id, user_id, company, role, jd_url, jd_summary,
                    stage, resume_version_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    application_id,
                    user_id,
                    company.strip(),
                    role.strip(),
                    jd_url.strip(),
                    jd_summary.strip(),
                    stage.strip() or "preparing",
                    resume_version_id,
                    now,
                    now,
                ),
            )
        return JobApplication(
            application_id=application_id,
            user_id=user_id,
            company=company.strip(),
            role=role.strip(),
            jd_url=jd_url.strip(),
            jd_summary=jd_summary.strip(),
            stage=stage.strip() or "preparing",
            resume_version_id=resume_version_id,
            created_at=now,
            updated_at=now,
        )

    def update_application(
        self,
        user_id: str,
        application_id: str,
        *,
        stage: str | None = None,
        jd_summary: str | None = None,
        resume_version_id: str | None = None,
    ) -> JobApplication | None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            existing = connection.execute(
                "SELECT * FROM applications WHERE application_id = ? AND user_id = ?",
                (application_id, user_id),
            ).fetchone()
            if existing is None:
                return None
            new_stage = stage if stage is not None else existing["stage"]
            new_summary = jd_summary if jd_summary is not None else existing["jd_summary"]
            new_resume = (
                resume_version_id if resume_version_id is not None else existing["resume_version_id"]
            )
            connection.execute(
                """
                UPDATE applications
                SET stage = ?, jd_summary = ?, resume_version_id = ?, updated_at = ?
                WHERE application_id = ? AND user_id = ?
                """,
                (new_stage, new_summary, new_resume, now, application_id, user_id),
            )
            updated = connection.execute(
                "SELECT * FROM applications WHERE application_id = ?",
                (application_id,),
            ).fetchone()
        return JobApplication(**dict(updated)) if updated else None

    def delete_application(self, user_id: str, application_id: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM applications WHERE application_id = ? AND user_id = ?",
                (application_id, user_id),
            )
        return cursor.rowcount > 0

    def save_resume_version(
        self,
        user_id: str,
        *,
        title: str,
        file_path: str,
        target_application_id: str | None = None,
        diff_summary: str = "",
    ) -> ResumeVersion:
        version_id = uuid.uuid4().hex
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO resume_versions(
                    version_id, user_id, title, file_path,
                    target_application_id, diff_summary, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    version_id,
                    user_id,
                    title.strip(),
                    file_path,
                    target_application_id,
                    diff_summary.strip(),
                    now,
                ),
            )
        return ResumeVersion(
            version_id=version_id,
            user_id=user_id,
            title=title.strip(),
            file_path=file_path,
            target_application_id=target_application_id,
            diff_summary=diff_summary.strip(),
            created_at=now,
        )

    def list_resume_versions(self, user_id: str) -> list[ResumeVersion]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM resume_versions WHERE user_id = ? ORDER BY created_at DESC",
                (user_id,),
            ).fetchall()
        return [ResumeVersion(**dict(row)) for row in rows]

    def save_run_trace(
        self,
        *,
        run_id: str,
        trace_id: str,
        user_id: str,
        conversation_id: str | None,
        route_mode: str,
        active_skill_id: str | None,
        step_count: int,
        tool_calls: list[dict[str, Any]],
        input_tokens: int = 0,
        output_tokens: int = 0,
        latency_ms: int = 0,
        status: str = "completed",
    ) -> AgentRunTrace:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO agent_run_traces(
                    run_id, trace_id, user_id, conversation_id, route_mode, active_skill_id,
                    step_count, tool_calls_json, input_tokens, output_tokens, latency_ms,
                    status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    route_mode = excluded.route_mode,
                    active_skill_id = excluded.active_skill_id,
                    step_count = excluded.step_count,
                    tool_calls_json = excluded.tool_calls_json,
                    input_tokens = excluded.input_tokens,
                    output_tokens = excluded.output_tokens,
                    latency_ms = excluded.latency_ms,
                    status = excluded.status
                """,
                (
                    run_id,
                    trace_id,
                    user_id,
                    conversation_id,
                    route_mode,
                    active_skill_id,
                    step_count,
                    json.dumps(tool_calls, ensure_ascii=False),
                    input_tokens,
                    output_tokens,
                    latency_ms,
                    status,
                    now,
                ),
            )
        return AgentRunTrace(
            run_id=run_id,
            trace_id=trace_id,
            user_id=user_id,
            conversation_id=conversation_id,
            route_mode=route_mode,
            active_skill_id=active_skill_id,
            step_count=step_count,
            tool_calls=tool_calls,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_ms=latency_ms,
            status=status,
            created_at=now,
        )

    def get_run_trace(self, user_id: str, run_id: str) -> AgentRunTrace | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_run_traces WHERE run_id = ? AND user_id = ?",
                (run_id, user_id),
            ).fetchone()
        if row is None:
            return None
        return AgentRunTrace(
            run_id=row["run_id"],
            trace_id=row["trace_id"],
            user_id=row["user_id"],
            conversation_id=row["conversation_id"],
            route_mode=row["route_mode"],
            active_skill_id=row["active_skill_id"],
            step_count=row["step_count"],
            tool_calls=json.loads(row["tool_calls_json"]),
            input_tokens=row["input_tokens"],
            output_tokens=row["output_tokens"],
            latency_ms=row["latency_ms"],
            status=row["status"],
            created_at=row["created_at"],
        )

    @staticmethod
    def serialize_document(document: KnowledgeDocument) -> dict[str, object]:
        return asdict(document)

    @staticmethod
    def _row_to_document(row: sqlite3.Row | None) -> KnowledgeDocument | None:
        return KnowledgeDocument(**dict(row)) if row else None
