"""保存求职项目、用户会话与消息历史的 SQLite 仓储。"""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from utils.config_handler import agent_config
from utils.path_tool import get_abs_path

_UNSET: Any = object()


@dataclass(frozen=True)
class JobProject:
    project_id: str
    name: str
    company: str
    role: str
    jd_summary: str
    conversation_count: int
    memory_count: int
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class ConversationSummary:
    conversation_id: str
    title: str
    preview: str
    created_at: str
    updated_at: str
    project_id: str | None = None


@dataclass(frozen=True)
class ConversationMessage:
    message_id: str
    role: str
    content: str
    traces: list[str]
    agent: str | None
    created_at: str


class ConversationRepository:
    """通过 user_id 约束所有项目与会话读写，避免跨账户访问。"""

    def __init__(self, database_path: str | Path | None = None):
        default_db = agent_config.get("database_path", "data/offerpilot.db")
        self.database_path = Path(database_path or get_abs_path(default_db))
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        return connection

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
            connection.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {declaration}")

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS job_projects (
                    project_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    company TEXT NOT NULL DEFAULT '',
                    role TEXT NOT NULL DEFAULT '',
                    jd_summary TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(user_id) REFERENCES users(user_id)
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_job_projects_user_updated
                ON job_projects(user_id, updated_at DESC)
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS conversations (
                    conversation_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    project_id TEXT,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(user_id) REFERENCES users(user_id)
                )
                """
            )
            self._ensure_column(connection, "conversations", "project_id", "TEXT")
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_conversations_user_updated
                ON conversations(user_id, updated_at DESC)
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_conversations_project
                ON conversations(user_id, project_id, updated_at DESC)
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS conversation_messages (
                    message_id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL,
                    message_order INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    traces_json TEXT NOT NULL DEFAULT '[]',
                    agent TEXT,
                    created_at TEXT NOT NULL,
                    UNIQUE(conversation_id, message_order),
                    FOREIGN KEY(conversation_id) REFERENCES conversations(conversation_id)
                )
                """
            )

    # ---------- 求职项目管理（Project Harness） ----------

    def _row_to_project(
        self,
        connection: sqlite3.Connection,
        row: sqlite3.Row | None,
    ) -> JobProject | None:
        if row is None:
            return None
        project_id = row["project_id"]
        user_id = row["user_id"]
        conv_count = connection.execute(
            "SELECT COUNT(*) FROM conversations WHERE user_id = ? AND project_id = ?",
            (user_id, project_id),
        ).fetchone()[0]
        mem_table_exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'memory_items'"
        ).fetchone()
        mem_count = 0
        if mem_table_exists:
            mem_count = connection.execute(
                """
                SELECT COUNT(*) FROM memory_items
                WHERE user_id = ? AND scope_key = ? AND memory_type = 'project_memory' AND status = 'active'
                """,
                (user_id, f"project:{project_id}"),
            ).fetchone()[0]
        return JobProject(
            project_id=project_id,
            name=row["name"],
            company=row["company"],
            role=row["role"],
            jd_summary=row["jd_summary"],
            conversation_count=int(conv_count),
            memory_count=int(mem_count),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def create_project(
        self,
        user_id: str,
        *,
        name: str,
        company: str = "",
        role: str = "",
        jd_summary: str = "",
    ) -> JobProject:
        clean_name = " ".join(name.split()).strip()[:80]
        if not clean_name:
            raise ValueError("项目名称不能为空")
        project_id = uuid.uuid4().hex[:16]
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            user_exists = connection.execute(
                "SELECT 1 FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
            if user_exists is None:
                raise ValueError(f"用户不存在：{user_id}")
            connection.execute(
                """
                INSERT INTO job_projects(
                    project_id, user_id, name, company, role, jd_summary, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    user_id,
                    clean_name,
                    company.strip()[:100],
                    role.strip()[:150],
                    jd_summary.strip()[:2000],
                    now,
                    now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM job_projects WHERE project_id = ?", (project_id,)
            ).fetchone()
            project = self._row_to_project(connection, row)
        assert project is not None
        return project

    def list_projects(self, user_id: str) -> list[JobProject]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM job_projects
                WHERE user_id = ?
                ORDER BY updated_at DESC
                """,
                (user_id,),
            ).fetchall()
            result: list[JobProject] = []
            for row in rows:
                item = self._row_to_project(connection, row)
                if item is not None:
                    result.append(item)
            return result

    def get_project(self, user_id: str, project_id: str) -> JobProject | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM job_projects WHERE project_id = ? AND user_id = ?",
                (project_id, user_id),
            ).fetchone()
            return self._row_to_project(connection, row)

    def update_project(
        self,
        user_id: str,
        project_id: str,
        *,
        name: str | None = None,
        company: str | None = None,
        role: str | None = None,
        jd_summary: str | None = None,
    ) -> JobProject | None:
        with self._connect() as connection:
            existing = connection.execute(
                "SELECT * FROM job_projects WHERE project_id = ? AND user_id = ?",
                (project_id, user_id),
            ).fetchone()
            if existing is None:
                return None
            next_name = existing["name"]
            if name is not None:
                cleaned = " ".join(name.split()).strip()[:80]
                if not cleaned:
                    raise ValueError("项目名称不能为空")
                next_name = cleaned
            next_company = existing["company"] if company is None else company.strip()[:100]
            next_role = existing["role"] if role is None else role.strip()[:150]
            next_jd = existing["jd_summary"] if jd_summary is None else jd_summary.strip()[:2000]
            now = datetime.now(timezone.utc).isoformat()
            connection.execute(
                """
                UPDATE job_projects
                SET name = ?, company = ?, role = ?, jd_summary = ?, updated_at = ?
                WHERE project_id = ? AND user_id = ?
                """,
                (next_name, next_company, next_role, next_jd, now, project_id, user_id),
            )
            updated = connection.execute(
                "SELECT * FROM job_projects WHERE project_id = ? AND user_id = ?",
                (project_id, user_id),
            ).fetchone()
            return self._row_to_project(connection, updated)

    def delete_project(self, user_id: str, project_id: str) -> bool:
        """删除项目时将旗下会话安全移回未归类（不误删对话记录），并清理项目级记忆。"""
        with self._connect() as connection:
            owned = connection.execute(
                "SELECT 1 FROM job_projects WHERE project_id = ? AND user_id = ?",
                (project_id, user_id),
            ).fetchone()
            if owned is None:
                return False
            connection.execute(
                "UPDATE conversations SET project_id = NULL WHERE user_id = ? AND project_id = ?",
                (user_id, project_id),
            )
            mem_table_exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'memory_items'"
            ).fetchone()
            if mem_table_exists:
                connection.execute(
                    "DELETE FROM memory_items WHERE user_id = ? AND scope_key = ? AND memory_type = 'project_memory'",
                    (user_id, f"project:{project_id}"),
                )
            connection.execute(
                "DELETE FROM job_projects WHERE project_id = ? AND user_id = ?",
                (project_id, user_id),
            )
        return True

    def list_project_sibling_digests(
        self,
        user_id: str,
        project_id: str,
        *,
        exclude_conversation_id: str | None = None,
        limit: int = 5,
    ) -> list[dict[str, str]]:
        """获取同项目下其他会话的标题与精炼摘要，辅助跨会话记忆关联。"""
        with self._connect() as connection:
            has_summary_table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'conversation_memory_summaries'"
            ).fetchone()
            params: list[object] = [user_id, project_id]
            exclude_sql = ""
            if exclude_conversation_id:
                exclude_sql = "AND c.conversation_id != ?"
                params.append(exclude_conversation_id)
            params.append(max(1, limit))

            if has_summary_table:
                rows = connection.execute(
                    f"""
                    SELECT
                        c.conversation_id,
                        c.title,
                        COALESCE(s.summary, '') AS summary,
                        COALESCE((
                            SELECT m.content FROM conversation_messages AS m
                            WHERE m.conversation_id = c.conversation_id AND m.role = 'assistant'
                            ORDER BY m.message_order DESC LIMIT 1
                        ), '') AS last_answer
                    FROM conversations AS c
                    LEFT JOIN conversation_memory_summaries AS s
                        ON s.conversation_id = c.conversation_id AND s.user_id = c.user_id
                    WHERE c.user_id = ? AND c.project_id = ? {exclude_sql}
                    ORDER BY c.updated_at DESC
                    LIMIT ?
                    """,
                    params,
                ).fetchall()
            else:
                rows = connection.execute(
                    f"""
                    SELECT
                        c.conversation_id,
                        c.title,
                        '' AS summary,
                        COALESCE((
                            SELECT m.content FROM conversation_messages AS m
                            WHERE m.conversation_id = c.conversation_id AND m.role = 'assistant'
                            ORDER BY m.message_order DESC LIMIT 1
                        ), '') AS last_answer
                    FROM conversations AS c
                    WHERE c.user_id = ? AND c.project_id = ? {exclude_sql}
                    ORDER BY c.updated_at DESC
                    LIMIT ?
                    """,
                    params,
                ).fetchall()

        digests: list[dict[str, str]] = []
        for row in rows:
            snippet = (row["summary"] or row["last_answer"] or "").strip()
            if not snippet:
                continue
            digests.append(
                {
                    "conversation_id": row["conversation_id"],
                    "title": row["title"],
                    "digest": snippet[:280],
                }
            )
        return digests

    # ---------- 会话管理 ----------

    def create_conversation(
        self,
        user_id: str,
        title: str,
        *,
        project_id: str | None = None,
    ) -> ConversationSummary:
        conversation_id = uuid.uuid4().hex
        normalized_title = " ".join(title.split()).strip()[:50] or "新会话"
        now = datetime.now(timezone.utc).isoformat()
        resolved_project_id = (project_id or "").strip() or None
        with self._connect() as connection:
            user_exists = connection.execute(
                "SELECT 1 FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
            if user_exists is None:
                raise ValueError(f"用户不存在：{user_id}")
            if resolved_project_id is not None:
                proj_exists = connection.execute(
                    "SELECT 1 FROM job_projects WHERE project_id = ? AND user_id = ?",
                    (resolved_project_id, user_id),
                ).fetchone()
                if proj_exists is None:
                    raise ValueError("所属求职项目不存在或无权访问")
                connection.execute(
                    "UPDATE job_projects SET updated_at = ? WHERE project_id = ?",
                    (now, resolved_project_id),
                )
            connection.execute(
                """
                INSERT INTO conversations(conversation_id, user_id, project_id, title, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (conversation_id, user_id, resolved_project_id, normalized_title, now, now),
            )
        return ConversationSummary(
            conversation_id=conversation_id,
            title=normalized_title,
            preview="",
            created_at=now,
            updated_at=now,
            project_id=resolved_project_id,
        )

    def list_conversations(
        self,
        user_id: str,
        *,
        project_id: str | None = None,
    ) -> list[ConversationSummary]:
        with self._connect() as connection:
            params: list[object] = [user_id]
            project_filter = ""
            if project_id is not None:
                project_filter = "AND c.project_id = ?"
                params.append(project_id)
            rows = connection.execute(
                f"""
                SELECT
                    c.conversation_id,
                    c.project_id,
                    c.title,
                    COALESCE((
                        SELECT m.content FROM conversation_messages AS m
                        WHERE m.conversation_id = c.conversation_id
                        ORDER BY m.message_order DESC LIMIT 1
                    ), '') AS preview,
                    c.created_at,
                    c.updated_at
                FROM conversations AS c
                WHERE c.user_id = ? {project_filter}
                ORDER BY c.updated_at DESC
                """,
                params,
            ).fetchall()
        return [ConversationSummary(**dict(row)) for row in rows]

    def get_conversation(
        self,
        user_id: str,
        conversation_id: str,
    ) -> tuple[ConversationSummary, list[ConversationMessage]] | None:
        with self._connect() as connection:
            conversation = connection.execute(
                """
                SELECT conversation_id, project_id, title, '' AS preview, created_at, updated_at
                FROM conversations WHERE conversation_id = ? AND user_id = ?
                """,
                (conversation_id, user_id),
            ).fetchone()
            if conversation is None:
                return None
            message_rows = connection.execute(
                """
                SELECT message_id, role, content, traces_json, agent, created_at
                FROM conversation_messages
                WHERE conversation_id = ? ORDER BY message_order ASC
                """,
                (conversation_id,),
            ).fetchall()

        messages = [
            ConversationMessage(
                message_id=row["message_id"],
                role=row["role"],
                content=row["content"],
                traces=json.loads(row["traces_json"]),
                agent=row["agent"],
                created_at=row["created_at"],
            )
            for row in message_rows
        ]
        return ConversationSummary(**dict(conversation)), messages

    def update_conversation(
        self,
        user_id: str,
        conversation_id: str,
        *,
        title: str | None = None,
        project_id: Any = _UNSET,
    ) -> ConversationSummary | None:
        """支持重命名会话与调整会话归属项目（传 project_id=None 表示移回未归类）。"""
        with self._connect() as connection:
            existing = connection.execute(
                """
                SELECT conversation_id, project_id, title, created_at, updated_at
                FROM conversations WHERE conversation_id = ? AND user_id = ?
                """,
                (conversation_id, user_id),
            ).fetchone()
            if existing is None:
                return None
            next_title = existing["title"]
            if title is not None:
                cleaned = " ".join(title.split()).strip()[:80]
                if not cleaned:
                    raise ValueError("会话名称不能为空")
                next_title = cleaned

            next_project_id = existing["project_id"]
            if project_id is not _UNSET:
                resolved = (str(project_id).strip() or None) if project_id is not None else None
                if resolved is not None:
                    proj_exists = connection.execute(
                        "SELECT 1 FROM job_projects WHERE project_id = ? AND user_id = ?",
                        (resolved, user_id),
                    ).fetchone()
                    if proj_exists is None:
                        raise ValueError("目标求职项目不存在或无权访问")
                next_project_id = resolved

            now = datetime.now(timezone.utc).isoformat()
            connection.execute(
                """
                UPDATE conversations
                SET title = ?, project_id = ?, updated_at = ?
                WHERE conversation_id = ? AND user_id = ?
                """,
                (next_title, next_project_id, now, conversation_id, user_id),
            )
            if next_project_id is not None:
                connection.execute(
                    "UPDATE job_projects SET updated_at = ? WHERE project_id = ?",
                    (now, next_project_id),
                )
            preview_row = connection.execute(
                """
                SELECT content FROM conversation_messages
                WHERE conversation_id = ?
                ORDER BY message_order DESC LIMIT 1
                """,
                (conversation_id,),
            ).fetchone()
        return ConversationSummary(
            conversation_id=conversation_id,
            project_id=next_project_id,
            title=next_title,
            preview=preview_row["content"] if preview_row else "",
            created_at=existing["created_at"],
            updated_at=now,
        )

    def add_message(
        self,
        user_id: str,
        conversation_id: str,
        *,
        role: str,
        content: str,
        traces: list[str] | None = None,
        agent: str | None = None,
    ) -> ConversationMessage:
        if role not in {"user", "assistant"}:
            raise ValueError(f"不支持的消息角色：{role}")
        message_id = uuid.uuid4().hex
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            conversation = connection.execute(
                """
                SELECT project_id FROM conversations WHERE conversation_id = ? AND user_id = ?
                """,
                (conversation_id, user_id),
            ).fetchone()
            if conversation is None:
                raise PermissionError("会话不存在或无权访问")
            next_order = connection.execute(
                """
                SELECT COALESCE(MAX(message_order), 0) + 1
                FROM conversation_messages WHERE conversation_id = ?
                """,
                (conversation_id,),
            ).fetchone()[0]
            connection.execute(
                """
                INSERT INTO conversation_messages(
                    message_id, conversation_id, message_order, role,
                    content, traces_json, agent, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    message_id,
                    conversation_id,
                    next_order,
                    role,
                    content,
                    json.dumps(traces or [], ensure_ascii=False),
                    agent,
                    now,
                ),
            )
            connection.execute(
                "UPDATE conversations SET updated_at = ? WHERE conversation_id = ?",
                (now, conversation_id),
            )
            if conversation["project_id"]:
                connection.execute(
                    "UPDATE job_projects SET updated_at = ? WHERE project_id = ?",
                    (now, conversation["project_id"]),
                )
        return ConversationMessage(
            message_id=message_id,
            role=role,
            content=content,
            traces=traces or [],
            agent=agent,
            created_at=now,
        )

    def delete_conversation(self, user_id: str, conversation_id: str) -> bool:
        with self._connect() as connection:
            owned = connection.execute(
                """
                SELECT 1 FROM conversations WHERE conversation_id = ? AND user_id = ?
                """,
                (conversation_id, user_id),
            ).fetchone()
            if owned is None:
                return False
            connection.execute(
                "DELETE FROM conversation_messages WHERE conversation_id = ?",
                (conversation_id,),
            )
            connection.execute(
                "DELETE FROM conversations WHERE conversation_id = ? AND user_id = ?",
                (conversation_id, user_id),
            )
        return True
