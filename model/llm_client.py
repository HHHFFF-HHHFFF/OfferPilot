"""通用大模型客户端：支持 OpenAI Chat Completions 与 Responses 双协议、多模态图片输入、分层超时与连接测试。"""

from __future__ import annotations

from collections.abc import Iterator
import json
import time
from dataclasses import dataclass
from typing import Any

import requests


@dataclass(frozen=True)
class LLMResponse:
    content: str
    model: str
    protocol: str
    latency_ms: int
    usage: dict[str, int]


@dataclass(frozen=True)
class ConnectionTestResult:
    ok: bool
    latency_ms: int
    protocol: str
    model: str
    message: str
    preview: str = ""


class UniversalLLMClient:
    """不绑定特定厂商，统一支持 DeepSeek / OpenAI / 通义千问等任意兼容端点。"""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model_name: str,
        protocol: str = "chat_completions",
        connect_timeout: float = 10.0,
        read_timeout: float = 90.0,
        enable_vision: bool = True,
    ):
        self.base_url = base_url.strip().rstrip("/")
        self.api_key = api_key.strip()
        self.model_name = model_name.strip()
        self.protocol = protocol if protocol in {"chat_completions", "responses"} else "chat_completions"
        self.connect_timeout = max(3.0, float(connect_timeout))
        self.read_timeout = max(15.0, min(300.0, float(read_timeout)))
        self.enable_vision = bool(enable_vision)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    def _endpoint(self) -> str:
        if self.protocol == "responses":
            if self.base_url.endswith("/responses"):
                return self.base_url
            return f"{self.base_url}/responses"
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        return f"{self.base_url}/chat/completions"

    def _attach_images_chat(
        self,
        messages: list[dict[str, Any]],
        images: list[str] | None,
    ) -> list[dict[str, Any]]:
        if not images or not self.enable_vision:
            return messages
        normalized = [dict(msg) for msg in messages]
        for idx in range(len(normalized) - 1, -1, -1):
            if normalized[idx].get("role") == "user":
                text = str(normalized[idx].get("content") or "")
                parts: list[dict[str, Any]] = [{"type": "text", "text": text}]
                for img in images[:4]:
                    parts.append({"type": "image_url", "image_url": {"url": img}})
                normalized[idx]["content"] = parts
                break
        return normalized

    def _build_responses_input(
        self,
        messages: list[dict[str, Any]],
        images: list[str] | None,
    ) -> tuple[str | None, list[dict[str, Any]]]:
        instructions_parts: list[str] = []
        items: list[dict[str, Any]] = []
        last_user_idx = -1
        for msg in messages:
            role = msg.get("role", "user")
            content = str(msg.get("content") or "")
            if role == "system":
                instructions_parts.append(content)
                continue
            item = {
                "role": "assistant" if role == "assistant" else "user",
                "content": [{"type": "input_text", "text": content}],
            }
            if item["role"] == "user":
                last_user_idx = len(items)
            items.append(item)

        if images and self.enable_vision and last_user_idx >= 0:
            for img in images[:4]:
                items[last_user_idx]["content"].append(
                    {"type": "input_image", "image_url": img}
                )
        instructions = "\n\n".join(instructions_parts).strip() or None
        return instructions, items

    @staticmethod
    def _extract_responses_text(data: dict[str, Any]) -> str:
        if isinstance(data.get("output_text"), str) and data["output_text"].strip():
            return data["output_text"].strip()
        chunks: list[str] = []
        for output_item in data.get("output") or []:
            if not isinstance(output_item, dict):
                continue
            for block in output_item.get("content") or []:
                if isinstance(block, dict) and block.get("type") in {"output_text", "text"}:
                    text = block.get("text")
                    if isinstance(text, str):
                        chunks.append(text)
        return "".join(chunks).strip()

    def invoke(
        self,
        messages: list[dict[str, Any]],
        *,
        images: list[str] | None = None,
        max_tokens: int | None = None,
        temperature: float = 0.3,
        read_timeout_override: float | None = None,
    ) -> LLMResponse:
        if not self.base_url or not self.api_key or not self.model_name:
            raise ValueError("尚未完整配置 Base URL、API Key 或模型名称")

        started = time.perf_counter()
        endpoint = self._endpoint()
        read_timeout = read_timeout_override or self.read_timeout

        if self.protocol == "responses":
            instructions, input_items = self._build_responses_input(messages, images)
            payload: dict[str, Any] = {
                "model": self.model_name,
                "input": input_items,
                "temperature": temperature,
            }
            if instructions:
                payload["instructions"] = instructions
            if max_tokens is not None:
                payload["max_output_tokens"] = max_tokens
        else:
            payload = {
                "model": self.model_name,
                "messages": self._attach_images_chat(messages, images),
                "temperature": temperature,
            }
            if max_tokens is not None:
                payload["max_tokens"] = max_tokens

        last_error: Exception | None = None
        for attempt in range(2):
            try:
                resp = requests.post(
                    endpoint,
                    headers=self._headers(),
                    json=payload,
                    timeout=(self.connect_timeout, read_timeout),
                )
                if resp.status_code in {429, 502, 503, 504} and attempt == 0:
                    time.sleep(1.2)
                    continue
                if resp.status_code >= 400:
                    detail = resp.text.strip()[:300]
                    raise RuntimeError(f"HTTP {resp.status_code}：{detail}")
                data = resp.json()
                latency_ms = int((time.perf_counter() - started) * 1000)

                if self.protocol == "responses":
                    text = self._extract_responses_text(data)
                    raw_usage = data.get("usage") or {}
                    usage = {
                        "input_tokens": int(raw_usage.get("input_tokens") or 0),
                        "output_tokens": int(raw_usage.get("output_tokens") or 0),
                    }
                else:
                    choices = data.get("choices") or []
                    if not choices:
                        raise RuntimeError("模型响应缺少 choices 内容")
                    message_obj = choices[0].get("message") or {}
                    text = str(message_obj.get("content") or "").strip()
                    raw_usage = data.get("usage") or {}
                    usage = {
                        "input_tokens": int(raw_usage.get("prompt_tokens") or 0),
                        "output_tokens": int(raw_usage.get("completion_tokens") or 0),
                    }

                return LLMResponse(
                    content=text,
                    model=self.model_name,
                    protocol=self.protocol,
                    latency_ms=latency_ms,
                    usage=usage,
                )
            except requests.Timeout as error:
                last_error = RuntimeError(
                    f"模型请求超时（连接上限 {self.connect_timeout:.0f}s / 读取上限 {read_timeout:.0f}s），可在设置中适当调高超时时间。"
                )
                if attempt == 0:
                    continue
                raise last_error from error
            except Exception as error:
                last_error = error
                break

        raise last_error or RuntimeError("模型调用失败")

    def stream_invoke(
        self,
        messages: list[dict[str, Any]],
        *,
        images: list[str] | None = None,
        max_tokens: int | None = None,
        temperature: float = 0.3,
        read_timeout_override: float | None = None,
    ) -> Iterator[str]:
        """原生 SSE 流式调用，兼容 Chat Completions 与 OpenAI Responses 双协议，逐 Token 产出文本。"""
        if not self.base_url or not self.api_key or not self.model_name:
            raise ValueError("尚未完整配置 Base URL、API Key 或模型名称")

        endpoint = self._endpoint()
        read_timeout = read_timeout_override or self.read_timeout

        if self.protocol == "responses":
            instructions, input_items = self._build_responses_input(messages, images)
            payload: dict[str, Any] = {
                "model": self.model_name,
                "input": input_items,
                "temperature": temperature,
                "stream": True,
            }
            if instructions:
                payload["instructions"] = instructions
            if max_tokens is not None:
                payload["max_output_tokens"] = max_tokens
        else:
            payload = {
                "model": self.model_name,
                "messages": self._attach_images_chat(messages, images),
                "temperature": temperature,
                "stream": True,
            }
            if max_tokens is not None:
                payload["max_tokens"] = max_tokens

        try:
            with requests.post(
                endpoint,
                headers=self._headers(),
                json=payload,
                timeout=(self.connect_timeout, read_timeout),
                stream=True,
            ) as resp:
                if resp.status_code >= 400:
                    detail = resp.text.strip()[:300]
                    raise RuntimeError(f"HTTP {resp.status_code}：{detail}")

                content_type = (resp.headers.get("Content-Type") or "").lower()
                if "application/json" in content_type:
                    data = resp.json()
                    if self.protocol == "responses":
                        text = self._extract_responses_text(data)
                    else:
                        choices = data.get("choices") or []
                        text = str((choices[0].get("message") or {}).get("content") or "") if choices else ""
                    if text:
                        yield text
                    return

                resp.encoding = "utf-8"
                for raw_line in resp.iter_lines(decode_unicode=True):
                    if not raw_line:
                        continue
                    line = raw_line.strip()
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if not data_str or data_str == "[DONE]":
                        continue
                    try:
                        event = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue

                    if self.protocol == "responses":
                        evt_type = event.get("type")
                        if evt_type == "response.output_text.delta":
                            delta = event.get("delta")
                            if isinstance(delta, str) and delta:
                                yield delta
                    else:
                        choices = event.get("choices") or []
                        if not choices:
                            continue
                        delta_obj = choices[0].get("delta") or {}
                        content = delta_obj.get("content")
                        if isinstance(content, str) and content:
                            yield content
        except requests.Timeout as error:
            raise RuntimeError(
                f"模型流式请求超时（连接上限 {self.connect_timeout:.0f}s / 读取上限 {read_timeout:.0f}s），可在设置中适当调高超时时间。"
            ) from error

    def test_connection(self) -> ConnectionTestResult:
        started = time.perf_counter()
        try:
            response = self.invoke(
                [{"role": "user", "content": "请仅回复：OK"}],
                max_tokens=16,
                temperature=0.0,
                read_timeout_override=min(25.0, self.read_timeout),
            )
            return ConnectionTestResult(
                ok=True,
                latency_ms=response.latency_ms,
                protocol=self.protocol,
                model=self.model_name,
                message=f"连接成功（{response.latency_ms}ms）",
                preview=response.content[:80],
            )
        except Exception as error:
            latency_ms = int((time.perf_counter() - started) * 1000)
            return ConnectionTestResult(
                ok=False,
                latency_ms=latency_ms,
                protocol=self.protocol,
                model=self.model_name,
                message=str(error),
            )
