"""自研 Career-Context MCP Server：将混合 RAG、分层薄弱点记忆与投递看板暴露为标准 MCP 服务。

可直接通过 stdio 运行供 OfferPilot 或 Cursor / Claude Desktop 跨端复用：
    python -m mcp_hub.career_server
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from storage.memory_repository import MemoryRepository
from storage.support_repository import SupportRepository

mcp = FastMCP("career-context-mcp")

_support_repo: SupportRepository | None = None
_memory_repo: MemoryRepository | None = None
_retriever: Any | None = None


def _db_path() -> str | None:
    return os.environ.get("OFFERPILOT_DB_PATH") or None


def _get_support_repo() -> SupportRepository:
    global _support_repo
    if _support_repo is None:
        _support_repo = SupportRepository(_db_path())
    return _support_repo


def _get_memory_repo() -> MemoryRepository:
    global _memory_repo
    if _memory_repo is None:
        _memory_repo = MemoryRepository(_db_path())
    return _memory_repo


def _hybrid_search_documents(query: str, top_k: int = 3) -> list[dict[str, Any]]:
    """优先调用混合 RAG（向量+FTS5+RRF+Rerank）；未配置远端 Embedding Key 时自动降级到 FTS5 关键词召回。"""
    repo = _get_support_repo()
    if os.environ.get("DASHSCOPE_API_KEY"):
        try:
            global _retriever
            if _retriever is None:
                from rag.vector_store import VectorStoreService

                _retriever = VectorStoreService(repo).get_retriever(
                    mode="hybrid_rerank",
                    top_k=top_k,
                )
            docs = _retriever.invoke(query)
            if docs:
                return [
                    {
                        "source": doc.metadata.get("source_name") or doc.metadata.get("source", "kb"),
                        "content": doc.page_content,
                        "score": doc.metadata.get("rerank_score") or doc.metadata.get("rrf_score"),
                    }
                    for doc in docs[:top_k]
                ]
        except Exception:
            pass

    keyword_hits = repo.search_knowledge_chunks(query, limit=top_k)
    if keyword_hits:
        return [
            {
                "source": hit.source_name,
                "content": hit.content,
                "score": round(hit.score, 4),
            }
            for hit in keyword_hits
        ]

    # 离线未入库时扫描本地 knowledge_base 目录做保守降级检索
    kb_dir = Path(os.environ.get("OFFERPILOT_KB_DIR", "data/knowledge_base"))
    if not kb_dir.exists():
        return []
    terms = [term.lower() for term in query.split() if len(term) >= 2] or [query.lower()]
    matches: list[tuple[int, str, str]] = []
    for path in sorted(kb_dir.glob("*.md")) + sorted(kb_dir.glob("*.txt")):
        text = path.read_text(encoding="utf-8", errors="ignore")
        lowered = text.lower()
        score = sum(lowered.count(term) for term in terms)
        if score > 0 or not matches:
            matches.append((score, path.name, text[:900]))
    matches.sort(key=lambda item: item[0], reverse=True)
    return [
        {"source": name, "content": snippet, "score": score}
        for score, name, snippet in matches[:top_k]
    ]


@mcp.tool()
def search_knowledge(query: str, top_k: int = 3) -> str:
    """检索个人求职知识库（八股笔记、面经与项目文档），支持混合检索与离线降级。"""
    hits = _hybrid_search_documents(query, top_k=max(1, min(10, int(top_k))))
    if not hits:
        return json.dumps({"query": query, "hits": [], "message": "知识库暂无匹配片段"}, ensure_ascii=False)
    return json.dumps({"query": query, "hits": hits}, ensure_ascii=False)


@mcp.tool()
def recall_weakness_memories(user_id: str, topic: str = "", limit: int = 8) -> str:
    """按复习紧迫度与掌握度从低到高召回当前用户的面试薄弱点记忆。"""
    items = _get_memory_repo().list_active_memories(
        user_id,
        memory_type="weakness",
        topic_keyword=topic or None,
        limit=max(1, min(20, int(limit))),
    )
    payload = [
        {
            "memory_id": item.memory_id,
            "topic": item.topic,
            "company_tag": item.company_tag,
            "mastery_level": item.mastery_level,
            "next_review_at": item.next_review_at,
            "content": item.content,
            "version": item.version,
        }
        for item in items
    ]
    return json.dumps({"user_id": user_id, "weaknesses": payload}, ensure_ascii=False)


@mcp.tool()
def list_applications(user_id: str, stage: str = "") -> str:
    """查询当前用户的求职投递看板记录。"""
    apps = _get_support_repo().list_applications(user_id, stage=stage or None)
    payload = [
        {
            "application_id": item.application_id,
            "company": item.company,
            "role": item.role,
            "stage": item.stage,
            "jd_summary": item.jd_summary,
            "resume_version_id": item.resume_version_id,
            "updated_at": item.updated_at,
        }
        for item in apps
    ]
    return json.dumps({"user_id": user_id, "applications": payload}, ensure_ascii=False)


@mcp.resource("career://profile/{user_id}")
def get_career_profile_resource(user_id: str) -> str:
    """以标准 MCP Resource 暴露当前求职画像。"""
    profiles = _get_memory_repo().list_active_memories(user_id, memory_type="profile", limit=15)
    return json.dumps(
        [{"key": item.memory_key, "content": item.content, "version": item.version} for item in profiles],
        ensure_ascii=False,
    )


@mcp.resource("career://weaknesses/{user_id}")
def get_due_weaknesses_resource(user_id: str) -> str:
    """以标准 MCP Resource 暴露按遗忘曲线排序的待复习薄弱点。"""
    return recall_weakness_memories(user_id=user_id, limit=10)


if __name__ == "__main__":
    mcp.run(transport="stdio")
