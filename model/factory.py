"""OfferPilot 模型工厂：统一管理本地 API 配置（Base URL / Key / 协议 / 超时 / 多模态开关）与向量模型。"""

from __future__ import annotations

import json
import os
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Optional

from langchain_community.embeddings import DashScopeEmbeddings
from langchain_core.embeddings import Embeddings

from model.llm_client import ConnectionTestResult, UniversalLLMClient
from utils.config_handler import rag_config
from utils.path_tool import get_abs_path

LOCAL_SETTINGS_PATH = Path(get_abs_path("data/local_settings.json"))

DEFAULT_BASE_URL = "https://api.deepseek.com/v1"
DEFAULT_CHAT_MODEL = "deepseek-chat"
DEFAULT_PROTOCOL = "chat_completions"
DEFAULT_TIMEOUT_SECONDS = 90
DEFAULT_ENABLE_VISION = True


def load_local_runtime_settings() -> dict[str, Any]:
    if not LOCAL_SETTINGS_PATH.exists():
        return {}
    try:
        data = json.loads(LOCAL_SETTINGS_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def get_effective_runtime_config() -> dict[str, Any]:
    local = load_local_runtime_settings()
    env_dashscope = os.environ.get("DASHSCOPE_API_KEY", "").strip()
    env_openai = os.environ.get("OPENAI_API_KEY", "").strip()
    env_deepseek = os.environ.get("DEEPSEEK_API_KEY", "").strip()

    api_key = str(local.get("api_key") or local.get("dashscope_api_key") or "").strip()
    base_url = str(local.get("base_url") or "").strip()
    chat_model_name = str(local.get("chat_model_name") or "").strip()

    if not api_key:
        if env_deepseek:
            api_key = env_deepseek
            base_url = base_url or "https://api.deepseek.com/v1"
            chat_model_name = chat_model_name or "deepseek-chat"
        elif env_openai:
            api_key = env_openai
            base_url = base_url or "https://api.openai.com/v1"
            chat_model_name = chat_model_name or "gpt-4o-mini"
        elif env_dashscope:
            api_key = env_dashscope
            base_url = base_url or "https://dashscope.aliyuncs.com/compatible-mode/v1"
            chat_model_name = chat_model_name or rag_config.get("chat_model_name", "qwen-plus")

    protocol = str(local.get("api_protocol") or DEFAULT_PROTOCOL).strip()
    if protocol not in {"chat_completions", "responses"}:
        protocol = DEFAULT_PROTOCOL

    try:
        timeout_seconds = int(local.get("request_timeout_seconds") or DEFAULT_TIMEOUT_SECONDS)
    except (TypeError, ValueError):
        timeout_seconds = DEFAULT_TIMEOUT_SECONDS
    timeout_seconds = max(15, min(300, timeout_seconds))

    enable_vision = bool(local.get("enable_vision", DEFAULT_ENABLE_VISION))

    return {
        "base_url": base_url or DEFAULT_BASE_URL,
        "api_key": api_key,
        "chat_model_name": chat_model_name or DEFAULT_CHAT_MODEL,
        "embedding_model_name": str(
            local.get("embedding_model_name") or rag_config.get("embedding_model_name", "text-embedding-v4")
        ),
        "api_protocol": protocol,
        "request_timeout_seconds": timeout_seconds,
        "enable_vision": enable_vision,
    }


def save_local_runtime_settings(updates: dict[str, Any]) -> dict[str, Any]:
    current = load_local_runtime_settings()
    for key, value in updates.items():
        if value is not None:
            current[key] = value.strip() if isinstance(value, str) else value
    LOCAL_SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOCAL_SETTINGS_PATH.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    refresh_models()
    return get_effective_runtime_config()


def get_active_chat_client() -> UniversalLLMClient | None:
    cfg = get_effective_runtime_config()
    if not cfg["api_key"] or not cfg["base_url"] or not cfg["chat_model_name"]:
        return None
    return UniversalLLMClient(
        base_url=cfg["base_url"],
        api_key=cfg["api_key"],
        model_name=cfg["chat_model_name"],
        protocol=cfg["api_protocol"],
        read_timeout=float(cfg["request_timeout_seconds"]),
        enable_vision=cfg["enable_vision"],
    )


def test_llm_connection(
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    chat_model_name: str | None = None,
    api_protocol: str | None = None,
    request_timeout_seconds: int | None = None,
) -> ConnectionTestResult:
    cfg = get_effective_runtime_config()
    client = UniversalLLMClient(
        base_url=(base_url or cfg["base_url"]).strip(),
        api_key=(api_key if api_key else cfg["api_key"]).strip(),
        model_name=(chat_model_name or cfg["chat_model_name"]).strip(),
        protocol=(api_protocol or cfg["api_protocol"]).strip(),
        read_timeout=float(request_timeout_seconds or cfg["request_timeout_seconds"]),
        enable_vision=cfg["enable_vision"],
    )
    return client.test_connection()


class BaseModelFactory(ABC):
    @abstractmethod
    def generator(self) -> Optional[Embeddings | UniversalLLMClient]:
        pass


class ChatModelFactory(BaseModelFactory):
    def generator(self) -> Optional[UniversalLLMClient]:
        return get_active_chat_client()


class EmbeddingsFactory(BaseModelFactory):
    def generator(self) -> Optional[Embeddings]:
        cfg = get_effective_runtime_config()
        return DashScopeEmbeddings(model=cfg["embedding_model_name"])


chat_model = ChatModelFactory().generator()
embed_model = EmbeddingsFactory().generator()


def refresh_models() -> None:
    global chat_model, embed_model
    chat_model = ChatModelFactory().generator()
    embed_model = EmbeddingsFactory().generator()
