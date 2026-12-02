"""Провайдер на OpenAI-совместимом Chat Completions API (SSE + function calling).

Поддерживает официальный OpenAI API и совместимые шлюзы через OPENAI_BASE_URL.
История агента хранится в формате Messages API; здесь она переводится в
формат чата OpenAI, а ответ модели сохраняется блоком ``openai_content``,
чтобы следующий вызов вернул tool_calls и их аргументы без потерь.
"""
import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx

from .llm import LLMError, StreamEvent, TextDelta, ToolCall, TurnComplete

OPENAI_BLOCK = "openai_content"


def to_openai_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["input_schema"],
            },
        }
        for t in tools
    ]


def to_openai_messages(system: str, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for msg in messages:
        role, content = msg["role"], msg["content"]
        if role == "user":
            if isinstance(content, str):
                out.append({"role": "user", "content": content})
                continue
            for block in content:
                if block.get("type") == "tool_result":
                    out.append({
                        "role": "tool",
                        "tool_call_id": block.get("tool_use_id", "unknown"),
                        "content": block.get("content", ""),
                    })
                elif block.get("type") == "text":
                    out.append({"role": "user", "content": block.get("text", "")})
            continue
        if role != "assistant":
            continue
        if isinstance(content, str):
            out.append({"role": "assistant", "content": content})
            continue
        text = ""
        calls: list[dict[str, Any]] = []
        for block in content:
            if block.get("type") == "text":
                text += block.get("text", "")
            elif block.get("type") == OPENAI_BLOCK:
                text += block.get("text", "")
                calls.extend(block.get("tool_calls", []))
        assistant: dict[str, Any] = {"role": "assistant", "content": text or None}
        if calls:
            assistant["tool_calls"] = calls
        out.append(assistant)
    return out


def _error_message(status: int, body: str) -> LLMError:
    text = body.lower()
    if status in (401, 403):
        if "country" in text or "region" in text or "territory" in text:
            return LLMError(
                "OpenAI API недоступен из вашего региона. Используйте разрешённый доступ "
                "или другой провайдер в backend/.env.", retryable=False,
            )
        return LLMError("Неверный OPENAI_API_KEY. Проверьте ключ в backend/.env.")
    if status == 429:
        return LLMError("Превышен лимит OpenAI API. Подождите и повторите.", retryable=True)
    if status == 404:
        return LLMError("Модель OpenAI не найдена. Проверьте OPENAI_MODEL и OPENAI_BASE_URL.")
    if status >= 500:
        return LLMError(f"OpenAI временно недоступен ({status}). Повторите запрос.", retryable=True)
    detail = body[:200].replace("\n", " ")
    return LLMError(f"OpenAI вернул ошибку {status}. {detail}".strip())


OLLAMA_BASE_URL = "http://127.0.0.1:11434/v1"


class OpenAIProvider:
    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str = "https://api.openai.com/v1",
        max_output_tokens: int = 4096,
        timeout: float = 120,
        transport: httpx.AsyncBaseTransport | None = None,
        reasoning_effort: str | None = None,
        provider_name: str = "OpenAI",
        trust_env: bool = True,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.max_output_tokens = max_output_tokens
        self.timeout = timeout
        self.transport = transport
        self.reasoning_effort = reasoning_effort
        self.provider_name = "Ollama" if self.base_url == OLLAMA_BASE_URL else provider_name
        self.trust_env = trust_env

    def build_request(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        body = {
            "model": self.model,
            "messages": to_openai_messages(system, messages),
            "tools": to_openai_tools(tools),
            "tool_choice": "auto",
            "temperature": 0.2,
            "max_tokens": self.max_output_tokens,
            "stream": True,
        }
        if self.reasoning_effort is not None:
            body["reasoning_effort"] = self.reasoning_effort
        return body

    async def stream_turn(
        self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> AsyncIterator[StreamEvent]:
        url = f"{self.base_url}/chat/completions"
        body = self.build_request(system, messages, tools)
        text_parts: list[str] = []
        calls: dict[int, dict[str, Any]] = {}
        finish = ""
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        try:
            async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport, trust_env=self.trust_env) as client:
                async with client.stream(
                    "POST", url, json=body,
                    headers=headers,
                ) as resp:
                    if resp.status_code == 404 and self.base_url == OLLAMA_BASE_URL:
                        raise LLMError(
                            f"Локальная модель {self.model} ещё недоступна в Ollama. "
                            "Если она скачивается, дождитесь окончания загрузки."
                        )
                    if resp.status_code != 200:
                        if self.provider_name != "OpenAI":
                            status = resp.status_code
                            raise LLMError(
                                f"{self.provider_name}: ошибка HTTP {status}. Проверьте модель, адрес и параметры доступа.",
                                retryable=status == 429 or status >= 500,
                            )
                        raise _error_message(resp.status_code, (await resp.aread()).decode("utf-8", "replace"))
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        payload = line[5:].strip()
                        if not payload or payload == "[DONE]":
                            break
                        try:
                            chunk = json.loads(payload)
                        except json.JSONDecodeError:
                            continue
                        for choice in chunk.get("choices", [])[:1]:
                            delta = choice.get("delta") or {}
                            piece = delta.get("content")
                            if piece:
                                text_parts.append(piece)
                                yield TextDelta(piece)
                            for item in delta.get("tool_calls") or []:
                                idx = item.get("index", 0)
                                slot = calls.setdefault(idx, {
                                    "id": "", "type": "function",
                                    "function": {"name": "", "arguments": ""},
                                })
                                if item.get("id"):
                                    slot["id"] = item["id"]
                                fn = item.get("function") or {}
                                if fn.get("name"):
                                    slot["function"]["name"] += fn["name"]
                                if fn.get("arguments"):
                                    slot["function"]["arguments"] += fn["arguments"]
                            if choice.get("finish_reason"):
                                finish = choice["finish_reason"]
        except httpx.TimeoutException as e:
            raise LLMError(f"{self.provider_name}: время ожидания ответа истекло. Повторите запрос.", retryable=True) from e
        except httpx.HTTPError as e:
            message = (
                "Нет соединения с локальным Ollama. Запустите Ollama на компьютере с backend."
                if self.base_url == OLLAMA_BASE_URL
                else f"Нет соединения с API модели ({self.provider_name}). Проверьте адрес сервера и подключение."
            )
            raise LLMError(message, retryable=True) from e

        parsed: list[dict[str, Any]] = []
        tool_calls: list[ToolCall] = []
        for idx in sorted(calls):
            raw = calls[idx]
            raw["id"] = raw["id"] or f"call_{uuid.uuid4().hex[:10]}"
            try:
                args = json.loads(raw["function"]["arguments"] or "{}")
            except json.JSONDecodeError:
                raise LLMError("Модель сформировала некорректный вызов инструмента. Переформулируйте запрос.",
                               retryable=True)
            if not isinstance(args, dict):
                args = {"value": args}
            parsed.append(raw)
            tool_calls.append(ToolCall(raw["id"], raw["function"]["name"], args))

        text = "".join(text_parts)
        if finish == "content_filter":
            stop = "refusal"
        elif tool_calls:
            stop = "tool_use"
        elif finish == "length":
            stop = "max_tokens"
        else:
            stop = "end_turn"
        if not text and not parsed and stop == "end_turn":
            raise LLMError("Пустой ответ OpenAI. Повторите запрос.", retryable=True)

        block = {"type": OPENAI_BLOCK, "text": text, "tool_calls": parsed}
        yield TurnComplete(assistant_content=[block], tool_calls=tool_calls, stop_reason=stop, text=text)
