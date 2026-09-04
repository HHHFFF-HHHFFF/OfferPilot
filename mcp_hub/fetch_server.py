"""外部网页抓取 MCP Server：带 SSRF 校验与正文提取，用于抓取公开招聘 JD 与技术文章。"""

from __future__ import annotations

import ipaddress
import json
import socket
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("offerpilot-fetch")


def _validate_public_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("仅支持 http/https 协议链接")
    hostname = (parsed.hostname or "").strip().lower()
    if not hostname or hostname in {"localhost", "127.0.0.1", "0.0.0.0", "::1"}:
        raise PermissionError("SSRF 安全策略禁止访问本地回环地址")
    try:
        ip = ipaddress.ip_address(hostname)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise PermissionError("SSRF 安全策略禁止访问内网 IP 地址")
    except ValueError:
        try:
            resolved = socket.gethostbyname(hostname)
            ip = ipaddress.ip_address(resolved)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                raise PermissionError("SSRF 安全策略禁止访问解析为内网的地址")
        except socket.gaierror:
            pass
    return parsed.geturl()


@mcp.tool()
def fetch_webpage(url: str, max_chars: int = 5000) -> str:
    """抓取公开招聘 JD 或技术文章网页并提取纯文本正文。"""
    safe_url = _validate_public_url(url)
    response = requests.get(
        safe_url,
        timeout=10,
        headers={"User-Agent": "OfferPilot-MCP-Fetch/1.0"},
    )
    response.raise_for_status()
    response.encoding = response.apparent_encoding or "utf-8"
    soup = BeautifulSoup(response.text, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "nav", "footer"]):
        tag.decompose()
    title = soup.title.string.strip() if soup.title and soup.title.string else ""
    text = "\n".join(line.strip() for line in soup.get_text("\n").splitlines() if line.strip())
    return json.dumps(
        {
            "url": safe_url,
            "title": title,
            "content": text[: max(200, min(12000, int(max_chars)))],
        },
        ensure_ascii=False,
    )


if __name__ == "__main__":
    mcp.run(transport="stdio")
