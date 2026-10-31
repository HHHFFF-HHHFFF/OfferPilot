"""管理求职工作记忆、画像记忆与带遗忘曲线的薄弱点事件记忆。"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from utils.config_handler import agent_config
from utils.document_security import redact_pii
from utils.path_tool import get_abs_path

SPACED_REVIEW_DAYS = (1, 3, 7, 14, 30)


@dataclass(frozen=True)
class WorkingMemory:
    summary: str
    recent_messages: list[dict[str, str]]
    summarized_message_count: int


@dataclass(frozen=True)
class MemoryItem:
    memory_id: str
    user_id: str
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
    sensitivity: str
    version: int
    status: str
    created_at: str
    updated_at: str
    last_accessed_at: str | None
    expires_at: str | None


class MemoryRepository:
    """以 SQLite 为事实源，管理按用户隔离的工作记忆、求职画像与薄弱点复习记忆。"""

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
                CREATE TABLE IF NOT EXISTS conversation_memory_summaries (
                    conversation_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    summarized_message_count INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS memory_items (
                    memory_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    scope_key TEXT NOT NULL DEFAULT '',
                    conversation_id TEXT,
                    memory_type TEXT NOT NULL,
                    memory_key TEXT NOT NULL,
                    agent_name TEXT NOT NULL DEFAULT '',
                    skill_id TEXT NOT NULL DEFAULT '',
                    topic TEXT NOT NULL DEFAULT '',
                    company_tag TEXT NOT NULL DEFAULT '',
                    mastery_level INTEGER NOT NULL DEFAULT 3,
                    next_review_at TEXT,
                    content TEXT NOT NULL,
                    source_message_ids_json TEXT NOT NULL DEFAULT '[]',
                    confidence REAL NOT NULL DEFAULT 1.0,
                    sensitivity TEXT NOT NULL DEFAULT 'normal',
                    version INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    last_accessed_at TEXT,
                    expires_at TEXT,
                    supersedes_id TEXT,
                    UNIQUE(user_id, scope_key, memory_type, memory_key)
                )
                """
            )
            self._ensure_column(connection, "memory_items", "scope_key", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(connection, "memory_items", "topic", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(connection, "memory_items", "company_tag", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(connection, "memory_items", "mastery_level", "INTEGER NOT NULL DEFAULT 3")
            self._ensure_column(connection, "memory_items", "next_review_at", "TEXT")
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_memory_items_lookup
                ON memory_items(user_id, memory_type, status, updated_at DESC)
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

    @staticmethod
    def _next_review_iso(mastery_level: int, base_dt: datetime | None = None) -> str:
        clamped = max(1, min(5, int(mastery_level)))
        now_dt = base_dt or datetime.now(timezone.utc)
        days = SPACED_REVIEW_DAYS[clamped - 1]
        return (now_dt + timedelta(days=days)).isoformat()

    def get_working_context(
        self,
        user_id: str,
        conversation_id: str,
        *,
        recent_limit: int = 8,
    ) -> WorkingMemory:
        with self._connect() as connection:
            owned = connection.execute(
                "SELECT 1 FROM conversations WHERE conversation_id = ? AND user_id = ?",
                (conversation_id, user_id),
            ).fetchone()
            if owned is None:
                raise PermissionError("会话不存在或无权访问")
            summary_row = connection.execute(
                """
                SELECT summary, summarized_message_count
                FROM conversation_memory_summaries
                WHERE conversation_id = ? AND user_id = ?
                """,
                (conversation_id, user_id),
            ).fetchone()
            rows = connection.execute(
                """
                SELECT role, content FROM conversation_messages
                WHERE conversation_id = ?
                ORDER BY message_order DESC LIMIT ?
                """,
                (conversation_id, max(0, recent_limit)),
            ).fetchall()

        recent_messages = [dict(row) for row in reversed(rows)]
        return WorkingMemory(
            summary=summary_row["summary"] if summary_row else "",
            recent_messages=recent_messages,
            summarized_message_count=(
                summary_row["summarized_message_count"] if summary_row else 0
            ),
        )

    def refresh_conversation_summary(
        self,
        user_id: str,
        conversation_id: str,
        *,
        retain_recent: int = 8,
        max_chars: int = 4000,
        summarizer: Callable[[str, list[dict[str, str]]], str] | None = None,
    ) -> WorkingMemory:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT m.role, m.content
                FROM conversation_messages AS m
                JOIN conversations AS c ON c.conversation_id = m.conversation_id
                WHERE m.conversation_id = ? AND c.user_id = ?
                ORDER BY m.message_order ASC
                """,
                (conversation_id, user_id),
            ).fetchall()
            if (
                not rows
                and connection.execute(
                    "SELECT 1 FROM conversations WHERE conversation_id = ? AND user_id = ?",
                    (conversation_id, user_id),
                ).fetchone()
                is None
            ):
                raise PermissionError("会话不存在或无权访问")

            existing_summary = connection.execute(
                """
                SELECT summary, summarized_message_count
                FROM conversation_memory_summaries
                WHERE conversation_id = ? AND user_id = ?
                """,
                (conversation_id, user_id),
            ).fetchone()
            previous_summary = existing_summary["summary"] if existing_summary else ""
            previous_count = existing_summary["summarized_message_count"] if existing_summary else 0
            split_at = max(0, len(rows) - max(0, retain_recent))
            new_rows = rows[min(previous_count, split_at) : split_at]
            new_messages = [dict(row) for row in new_rows if row["content"].strip()]
            if summarizer is not None:
                summary = summarizer(previous_summary, new_messages)
            else:
                summary_lines = [previous_summary] if previous_summary else []
                summary_lines.extend(
                    f"{'用户' if row['role'] == 'user' else 'OfferPilot'}：{row['content'].strip()}"
                    for row in new_rows
                    if row["content"].strip()
                )
                summary = "\n".join(summary_lines)
            summary, _ = redact_pii(summary.strip())
            if len(summary) > max_chars:
                summary = summary[:max_chars]
            now = datetime.now(timezone.utc).isoformat()
            connection.execute(
                """
                INSERT INTO conversation_memory_summaries(
                    conversation_id, user_id, summary,
                    summarized_message_count, updated_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(conversation_id) DO UPDATE SET
                    user_id = excluded.user_id,
                    summary = excluded.summary,
                    summarized_message_count = excluded.summarized_message_count,
                    updated_at = excluded.updated_at
                """,
                (conversation_id, user_id, summary, split_at, now),
            )

        return self.get_working_context(user_id, conversation_id, recent_limit=retain_recent)

    def upsert_weakness_episode(
        self,
        user_id: str,
        *,
        topic: str,
        summary: str,
        company_tag: str = "",
        mastery_level: int = 2,
        conversation_id: str | None = None,
        source_message_ids: list[str] | None = None,
        skill_id: str = "interview_postmortem",
        ttl_days: int = 180,
    ) -> MemoryItem:
        """沉淀面试暴露的薄弱点，重复暴露时自动升级版本并降低掌握度以缩短复习间隔。"""
        clean_topic = " ".join(topic.strip().split()) or "综合工程能力"
        clean_summary, _ = redact_pii(summary.strip())
        memory_key = hashlib.sha256(clean_topic.lower().encode("utf-8")).hexdigest()[:24]
        scope_key = clean_topic.lower()[:64]
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat()
        expires_at = (now_dt + timedelta(days=ttl_days)).isoformat()
        source_json = json.dumps(source_message_ids or [], ensure_ascii=False)
        clamped_mastery = max(1, min(5, int(mastery_level)))

        with self._connect() as connection:
            existing = connection.execute(
                """
                SELECT memory_id, version, created_at, mastery_level FROM memory_items
                WHERE user_id = ? AND scope_key = ?
                  AND memory_type = 'weakness' AND memory_key = ?
                """,
                (user_id, scope_key, memory_key),
            ).fetchone()
            if existing:
                memory_id = existing["memory_id"]
                version = existing["version"] + 1
                created_at = existing["created_at"]
                effective_mastery = max(1, min(existing["mastery_level"], clamped_mastery) - 1)
                next_review_at = self._next_review_iso(effective_mastery, now_dt)
                connection.execute(
                    """
                    UPDATE memory_items SET
                        conversation_id = ?, content = ?, source_message_ids_json = ?,
                        topic = ?, company_tag = ?, mastery_level = ?, next_review_at = ?,
                        confidence = 1.0, version = ?, status = 'active',
                        agent_name = 'post_memory_node', skill_id = ?,
                        updated_at = ?, last_accessed_at = NULL, expires_at = ?
                    WHERE memory_id = ?
                    """,
                    (
                        conversation_id,
                        clean_summary,
                        source_json,
                        clean_topic,
                        company_tag.strip(),
                        effective_mastery,
                        next_review_at,
                        version,
                        skill_id,
                        now,
                        expires_at,
                        memory_id,
                    ),
                )
            else:
                memory_id = uuid.uuid4().hex
                version = 1
                created_at = now
                effective_mastery = clamped_mastery
                next_review_at = self._next_review_iso(effective_mastery, now_dt)
                connection.execute(
                    """
                    INSERT INTO memory_items(
                        memory_id, user_id, scope_key, conversation_id,
                        memory_type, memory_key, agent_name, skill_id,
                        topic, company_tag, mastery_level, next_review_at,
                        content, source_message_ids_json,
                        confidence, sensitivity, version, status,
                        created_at, updated_at, expires_at
                    ) VALUES (?, ?, ?, ?, 'weakness', ?, 'post_memory_node', ?,
                              ?, ?, ?, ?, ?, ?, 1.0, 'normal', ?, 'active', ?, ?, ?)
                    """,
                    (
                        memory_id,
                        user_id,
                        scope_key,
                        conversation_id,
                        memory_key,
                        skill_id,
                        clean_topic,
                        company_tag.strip(),
                        effective_mastery,
                        next_review_at,
                        clean_summary,
                        source_json,
                        version,
                        created_at,
                        now,
                        expires_at,
                    ),
                )

        return MemoryItem(
            memory_id=memory_id,
            user_id=user_id,
            scope_key=scope_key,
            conversation_id=conversation_id,
            memory_type="weakness",
            memory_key=memory_key,
            agent_name="post_memory_node",
            skill_id=skill_id,
            topic=clean_topic,
            company_tag=company_tag.strip(),
            mastery_level=effective_mastery,
            next_review_at=next_review_at,
            content=clean_summary,
            confidence=1.0,
            sensitivity="normal",
            version=version,
            status="active",
            created_at=created_at,
            updated_at=now,
            last_accessed_at=None,
            expires_at=expires_at,
        )

    def upsert_profile_fact(
        self,
        user_id: str,
        *,
        profile_key: str,
        content: str,
        source_message_ids: list[str] | None = None,
        confidence: float = 0.9,
    ) -> MemoryItem:
        clean_content, _ = redact_pii(content.strip())
        now = datetime.now(timezone.utc).isoformat()
        source_json = json.dumps(source_message_ids or [], ensure_ascii=False)
        with self._connect() as connection:
            existing = connection.execute(
                """
                SELECT memory_id, version, created_at FROM memory_items
                WHERE user_id = ? AND scope_key = ''
                  AND memory_type = 'profile' AND memory_key = ?
                """,
                (user_id, profile_key),
            ).fetchone()
            if existing:
                memory_id = existing["memory_id"]
                version = existing["version"] + 1
                created_at = existing["created_at"]
                connection.execute(
                    """
                    UPDATE memory_items SET
                        content = ?, source_message_ids_json = ?,
                        confidence = ?, version = ?, status = 'active',
                        updated_at = ?, last_accessed_at = NULL
                    WHERE memory_id = ?
                    """,
                    (clean_content, source_json, confidence, version, now, memory_id),
                )
            else:
                memory_id = uuid.uuid4().hex
                version = 1
                created_at = now
                connection.execute(
                    """
                    INSERT INTO memory_items(
                        memory_id, user_id, scope_key, conversation_id,
                        memory_type, memory_key, agent_name, skill_id,
                        topic, company_tag, mastery_level, next_review_at,
                        content, source_message_ids_json,
                        confidence, sensitivity, version, status,
                        created_at, updated_at, expires_at
                    ) VALUES (?, ?, '', NULL, 'profile', ?, '', '',
                              ?, '', 5, NULL, ?, ?, ?, 'low', ?, 'active', ?, ?, NULL)
                    """,
                    (
                        memory_id,
                        user_id,
                        profile_key,
                        profile_key,
                        clean_content,
                        source_json,
                        confidence,
                        version,
                        created_at,
                        now,
                    ),
                )

        return MemoryItem(
            memory_id=memory_id,
            user_id=user_id,
            scope_key="",
            conversation_id=None,
            memory_type="profile",
            memory_key=profile_key,
            agent_name="",
            skill_id="",
            topic=profile_key,
            company_tag="",
            mastery_level=5,
            next_review_at=None,
            content=clean_content,
            confidence=confidence,
            sensitivity="low",
            version=version,
            status="active",
            created_at=created_at,
            updated_at=now,
            last_accessed_at=None,
            expires_at=None,
        )

    def list_active_memories(
        self,
        user_id: str,
        *,
        memory_type: str | None = None,
        topic_keyword: str | None = None,
        limit: int = 20,
    ) -> list[MemoryItem]:
        now = datetime.now(timezone.utc).isoformat()
        clauses = [
            "user_id = ?",
            "status = 'active'",
            "(expires_at IS NULL OR expires_at > ?)",
        ]
        params: list[object] = [user_id, now]
        if memory_type:
            clauses.append("memory_type = ?")
            params.append(memory_type)
        if topic_keyword:
            clauses.append("(topic LIKE ? OR content LIKE ? OR company_tag LIKE ?)")
            pattern = f"%{topic_keyword.strip()}%"
            params.extend([pattern, pattern, pattern])

        order_clause = (
            "CASE WHEN next_review_at IS NULL THEN 1 ELSE 0 END ASC, "
            "next_review_at ASC, mastery_level ASC, updated_at DESC"
            if memory_type == "weakness"
            else "updated_at DESC"
        )
        params.append(max(0, limit))
        with self._connect() as connection:
            rows = connection.execute(
                f"""
                SELECT * FROM memory_items
                WHERE {' AND '.join(clauses)}
                ORDER BY {order_clause}
                LIMIT ?
                """,
                params,
            ).fetchall()
            memory_ids = [row["memory_id"] for row in rows]
            if memory_ids:
                placeholders = ",".join("?" for _ in memory_ids)
                connection.execute(
                    f"UPDATE memory_items SET last_accessed_at = ? WHERE memory_id IN ({placeholders})",
                    [now, *memory_ids],
                )
        return [self._row_to_memory(row) for row in rows]

    def update_memory(
        self,
        user_id: str,
        memory_id: str,
        *,
        content: str | None = None,
        mastery_level: int | None = None,
    ) -> MemoryItem | None:
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat()
        with self._connect() as connection:
            existing = connection.execute(
                """
                SELECT * FROM memory_items
                WHERE memory_id = ? AND user_id = ? AND status = 'active'
                """,
                (memory_id, user_id),
            ).fetchone()
            if existing is None:
                return None

            new_content = existing["content"]
            if content is not None:
                cleaned, _ = redact_pii(content.strip())
                if not cleaned:
                    raise ValueError("记忆内容不能为空")
                new_content = cleaned

            new_mastery = existing["mastery_level"]
            new_next_review = existing["next_review_at"]
            if mastery_level is not None:
                new_mastery = max(1, min(5, int(mastery_level)))
                if existing["memory_type"] == "weakness":
                    new_next_review = self._next_review_iso(new_mastery, now_dt)

            connection.execute(
                """
                UPDATE memory_items
                SET content = ?, mastery_level = ?, next_review_at = ?,
                    version = version + 1, updated_at = ?
                WHERE memory_id = ? AND user_id = ?
                """,
                (new_content, new_mastery, new_next_review, now, memory_id, user_id),
            )
            updated = connection.execute(
                "SELECT * FROM memory_items WHERE memory_id = ?",
                (memory_id,),
            ).fetchone()
        return self._row_to_memory(updated) if updated else None

    def delete_user_memory(self, user_id: str, memory_id: str) -> bool:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE memory_items
                SET status = 'deleted', updated_at = ?
                WHERE memory_id = ? AND user_id = ? AND status = 'active'
                """,
                (now, memory_id, user_id),
            )
        return cursor.rowcount > 0

    def upsert_project_memory(
        self,
        user_id: str,
        project_id: str,
        *,
        memory_key: str,
        topic: str,
        content: str,
        conversation_id: str | None = None,
        source_message_ids: list[str] | None = None,
        confidence: float = 0.9,
        skill_id: str = "project_memory_evolve",
    ) -> MemoryItem:
        """在指定求职项目作用域下写入或演进跨会话共享记忆（同 key 覆盖升级版本）。"""
        clean_project = project_id.strip()
        if not clean_project:
            raise ValueError("project_id 不能为空")
        clean_key = "_".join(memory_key.strip().lower().split())[:64] or "project_note"
        clean_topic = " ".join(topic.strip().split())[:60] or clean_key
        clean_content, _ = redact_pii(content.strip())
        if not clean_content:
            raise ValueError("项目记忆内容不能为空")
        scope_key = f"project:{clean_project}"
        now = datetime.now(timezone.utc).isoformat()
        source_json = json.dumps(source_message_ids or [], ensure_ascii=False)

        with self._connect() as connection:
            existing = connection.execute(
                """
                SELECT memory_id, version, created_at FROM memory_items
                WHERE user_id = ? AND scope_key = ?
                  AND memory_type = 'project_memory' AND memory_key = ?
                """,
                (user_id, scope_key, clean_key),
            ).fetchone()
            if existing:
                memory_id = existing["memory_id"]
                version = int(existing["version"]) + 1
                created_at = existing["created_at"]
                connection.execute(
                    """
                    UPDATE memory_items SET
                        conversation_id = ?, topic = ?, content = ?,
                        source_message_ids_json = ?, confidence = ?,
                        version = ?, status = 'active', skill_id = ?,
                        agent_name = 'project_memory_evolver',
                        updated_at = ?, last_accessed_at = NULL
                    WHERE memory_id = ?
                    """,
                    (
                        conversation_id,
                        clean_topic,
                        clean_content,
                        source_json,
                        confidence,
                        version,
                        skill_id,
                        now,
                        memory_id,
                    ),
                )
            else:
                memory_id = uuid.uuid4().hex
                version = 1
                created_at = now
                connection.execute(
                    """
                    INSERT INTO memory_items(
                        memory_id, user_id, scope_key, conversation_id,
                        memory_type, memory_key, agent_name, skill_id,
                        topic, company_tag, mastery_level, next_review_at,
                        content, source_message_ids_json, confidence,
                        sensitivity, version, status, created_at, updated_at,
                        last_accessed_at, expires_at, supersedes_id
                    ) VALUES (?, ?, ?, ?, 'project_memory', ?, 'project_memory_evolver', ?,
                              ?, '', 3, NULL, ?, ?, ?, 'low', 1, 'active', ?, ?, NULL, NULL, NULL)
                    """,
                    (
                        memory_id,
                        user_id,
                        scope_key,
                        conversation_id,
                        clean_key,
                        skill_id,
                        clean_topic,
                        clean_content,
                        source_json,
                        confidence,
                        created_at,
                        now,
                    ),
                )
        return MemoryItem(
            memory_id=memory_id,
            user_id=user_id,
            scope_key=scope_key,
            conversation_id=conversation_id,
            memory_type="project_memory",
            memory_key=clean_key,
            agent_name="project_memory_evolver",
            skill_id=skill_id,
            topic=clean_topic,
            company_tag="",
            mastery_level=3,
            next_review_at=None,
            content=clean_content,
            confidence=confidence,
            sensitivity="low",
            version=version,
            status="active",
            created_at=created_at,
            updated_at=now,
            last_accessed_at=None,
            expires_at=None,
        )

    def list_project_memories(
        self,
        user_id: str,
        project_id: str,
        *,
        limit: int = 20,
    ) -> list[MemoryItem]:
        """按求职项目作用域严格隔离读取跨会话共享记忆。"""
        scope_key = f"project:{project_id.strip()}"
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM memory_items
                WHERE user_id = ? AND scope_key = ?
                  AND memory_type = 'project_memory' AND status = 'active'
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (user_id, scope_key, max(1, limit)),
            ).fetchall()
        return [self._row_to_memory(row) for row in rows]

    def delete_project_memories(self, user_id: str, project_id: str) -> int:
        scope_key = f"project:{project_id.strip()}"
        with self._connect() as connection:
            cursor = connection.execute(
                """
                DELETE FROM memory_items
                WHERE user_id = ? AND scope_key = ? AND memory_type = 'project_memory'
                """,
                (user_id, scope_key),
            )
        return cursor.rowcount

    def delete_conversation_memory(self, user_id: str, conversation_id: str) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                DELETE FROM conversation_memory_summaries
                WHERE conversation_id = ? AND user_id = ?
                """,
                (conversation_id, user_id),
            )

    def compact_memories(self, *, max_weaknesses_per_user: int = 50) -> int:
        now = datetime.now(timezone.utc).isoformat()
        affected = 0
        with self._connect() as connection:
            expired = connection.execute(
                """
                UPDATE memory_items
                SET status = 'expired', updated_at = ?
                WHERE status = 'active' AND expires_at IS NOT NULL AND expires_at <= ?
                """,
                (now, now),
            )
            affected += expired.rowcount

            users = connection.execute(
                "SELECT DISTINCT user_id FROM memory_items WHERE status = 'active' AND memory_type = 'weakness'"
            ).fetchall()
            for user_row in users:
                overflow_rows = connection.execute(
                    """
                    SELECT memory_id FROM memory_items
                    WHERE user_id = ? AND memory_type = 'weakness' AND status = 'active'
                    ORDER BY mastery_level ASC, updated_at DESC
                    LIMIT -1 OFFSET ?
                    """,
                    (user_row["user_id"], max(1, max_weaknesses_per_user)),
                ).fetchall()
                for overflow in overflow_rows:
                    connection.execute(
                        "UPDATE memory_items SET status = 'archived', updated_at = ? WHERE memory_id = ?",
                        (now, overflow["memory_id"]),
                    )
                    affected += 1
        return affected

    @staticmethod
    def _row_to_memory(row: sqlite3.Row) -> MemoryItem:
        return MemoryItem(
            memory_id=row["memory_id"],
            user_id=row["user_id"],
            scope_key=row["scope_key"] or "",
            conversation_id=row["conversation_id"],
            memory_type=row["memory_type"],
            memory_key=row["memory_key"],
            agent_name=row["agent_name"] or "",
            skill_id=row["skill_id"] or "",
            topic=row["topic"] or "",
            company_tag=row["company_tag"] or "",
            mastery_level=int(row["mastery_level"] or 3),
            next_review_at=row["next_review_at"],
            content=row["content"],
            confidence=float(row["confidence"]),
            sensitivity=row["sensitivity"],
            version=int(row["version"]),
            status=row["status"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            last_accessed_at=row["last_accessed_at"],
            expires_at=row["expires_at"],
        )
