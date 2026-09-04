"""受限工作区文件系统 MCP Server：支持安全读取简历/源码与审批后写入新版简历。"""

from __future__ import annotations

import json
import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("offerpilot-filesystem")

FORBIDDEN_PARTS = {".git", ".env", "node_modules", "__pycache__", ".venv", "chroma_db"}


def _workspace_root() -> Path:
    root = Path(os.environ.get("OFFERPILOT_WORKSPACE_ROOT", "data/workspace")).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _project_root() -> Path:
    return Path(os.environ.get("OFFERPILOT_PROJECT_ROOT", ".")).resolve()


def _resolve_safe_path(relative_path: str, *, allow_project_read: bool = False) -> Path:
    cleaned = relative_path.strip().replace("\\", "/")
    if cleaned.startswith("project:"):
        if not allow_project_read:
            raise PermissionError("禁止向项目源码目录写入文件，写操作仅允许在受限工作区执行。")
        base = _project_root()
        target_rel = cleaned[len("project:") :].lstrip("/")
    else:
        base = _workspace_root()
        target_rel = cleaned.lstrip("/")

    candidate = (base / target_rel).resolve()
    try:
        candidate.relative_to(base)
    except ValueError as error:
        raise PermissionError(f"禁止路径穿越访问工作区外的文件：{relative_path}") from error

    if any(part in FORBIDDEN_PARTS or part.startswith(".env") for part in candidate.parts):
        raise PermissionError(f"安全策略禁止访问敏感目录或密钥文件：{relative_path}")
    return candidate


@mcp.tool()
def list_workspace_files(subdir: str = "") -> str:
    """列出工作区内的简历、笔记与文档文件（传 `project:` 可只读查看项目顶层模块）。"""
    base = _resolve_safe_path(subdir or ".", allow_project_read=True)
    if not base.exists() or not base.is_dir():
        return json.dumps({"files": [], "error": f"目录不存在：{subdir}"}, ensure_ascii=False)
    items: list[dict[str, object]] = []
    for entry in sorted(base.iterdir(), key=lambda p: (not p.is_dir(), p.name)):
        if entry.name in FORBIDDEN_PARTS or entry.name.startswith("."):
            continue
        items.append(
            {
                "name": entry.name,
                "type": "dir" if entry.is_dir() else "file",
                "size": entry.stat().st_size if entry.is_file() else 0,
            }
        )
    return json.dumps({"dir": subdir or ".", "entries": items[:60]}, ensure_ascii=False)


@mcp.tool()
def read_workspace_file(relative_path: str, max_chars: int = 6000) -> str:
    """安全读取工作区文件或 `project:<path>` 只读源码文件，用于代码级简历核验。"""
    target = _resolve_safe_path(relative_path, allow_project_read=True)
    if not target.exists() or not target.is_file():
        raise FileNotFoundError(f"文件不存在：{relative_path}")
    content = target.read_text(encoding="utf-8", errors="ignore")
    truncated = len(content) > max_chars
    return json.dumps(
        {
            "path": relative_path,
            "truncated": truncated,
            "content": content[:max_chars],
        },
        ensure_ascii=False,
    )


@mcp.tool()
def write_workspace_file(relative_path: str, content: str) -> str:
    """在受限工作区写入新版简历或复盘笔记（禁止直接覆盖 resume_master.md，需经 HITL 审批调用）。"""
    normalized = relative_path.strip().replace("\\", "/").lstrip("/")
    if normalized == "resume_master.md":
        raise PermissionError("安全策略禁止直接覆盖主简历 resume_master.md，请另存为新版本文件名。")
    target = _resolve_safe_path(normalized, allow_project_read=False)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return json.dumps(
        {
            "status": "written",
            "path": normalized,
            "bytes": len(content.encode("utf-8")),
        },
        ensure_ascii=False,
    )


if __name__ == "__main__":
    mcp.run(transport="stdio")
