"""Провайдер на Google Gemini API (REST, стриминг SSE + function calling).

Цикл агента хранит историю в формате Messages API (см. llm.py). Здесь она
переводится в формат Gemini «contents» на каждом шаге. Ответ модели сохраняется
в истории как есть (части Gemini, включая thoughtSignature), чтобы при
следующем шаге вернуть их модели без изменений.
"""
import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx

from .llm import LLMError, StreamEvent, TextDelta, ToolCall, TurnComplete

API_BASE = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_BLOCK = "gemini_content"  # тип блока ассистента в истории


# ---------- схема инструментов: JSON Schema → подмножество OpenAPI, которое понимает Gemini ----------

_KEEP = {"type", "description", "properties", "required", "enum", "items", "minimum", "maximum", "nullable"}


def to_gemini_schema(node: Any) -> Any:
    if isinstance(node, list):
        return [to_gemini_schema(v) for v in node]
    if not isinstance(node, dict):
        return node
    node = dict(node)
    if "anyOf" in node:
        options = node.pop("anyOf")
        variants = [v for v in options if v.get("type") != "null"]
        base = variants[0] if len(variants) == 1 else {"type": "string"}
        node = {**base, **node}
        if len(variants) < len(options):
            node["nullable"] = True
    if "exclusiveMinimum" in node:
        node.setdefault("minimum", node.pop("exclusiveMinimum"))
    if "const" in node:
        node["enum"] = [node.pop("const")]
    notes = []
    if "pattern" in node:
        notes.append(f"формат: {node['pattern']}")
    if node.get("format") == "date":
        notes.append("дата ГГГГ-ММ-ДД")
    if notes and "description" in node:
        node["description"] = f"{node['description']} ({'; '.join(notes)})"
    out: dict[str, Any] = {}
    for k, v in node.items():
        if k not in _KEEP:
            continue
        if k == "properties":
            out[k] = {name: to_gemini_schema(p) for name, p in v.items()}
        elif k == "items":
            out[k] = to_gemini_schema(v)
        else:
            out[k] = v
    return out


def to_gemini_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    decls = []
    for t in tools:
        params = to_gemini_schema(t["input_schema"])
        decl: dict[str, Any] = {"name": t["name"], "description": t["description"]}
        if params.get("properties"):
            decl["parameters"] = params
        decls.append(decl)
    return [{"functionDeclarations": decls}]


# ---------- история: Messages API → Gemini contents ----------

def to_gemini_contents(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    contents: list[dict[str, Any]] = []
    call_names: dict[str, str] = {}  # id вызова → имя функции (functionResponse требует имя)
    for msg in messages:
        content = msg["content"]
        if msg["role"] == "assistant":
            for block in content:
                if isinstance(block, dict) and block.get("type") == GEMINI_BLOCK:
                    call_names.update(block.get("call_names", {}))
                    contents.append({"role": "model", "parts": block["parts"]})
            continue
        if isinstance(content, str):
            contents.append({"role": "user", "parts": [{"text": content}]})
            continue
        parts = []
        for block in content:
            if block.get("type") == "tool_result":
                raw = block.get("content", "")
                try:
                    payload = json.loads(raw) if isinstance(raw, str) else raw
                except json.JSONDecodeError:
                    payload = {"text": raw}
                if not isinstance(payload, dict):
                    payload = {"result": payload}
                key = "error" if block.get("is_error") else "output"
                name = call_names.get(block["tool_use_id"], "unknown")
                parts.append({"functionResponse": {"id": block["tool_use_id"], "name": name,
                                                   "response": {key: payload}}})
            elif block.get("type") == "text":
                parts.append({"text": block["text"]})
        if parts:
            contents.append({"role": "user", "parts": parts})
    return contents


def _merge_parts(parts: list[dict[str, Any]], new: list[dict[str, Any]]) -> None:
    """Склеивает текстовые куски стрима; остальные части (вызовы функций) добавляет как есть."""
    for p in new:
        is_text = "text" in p and not p.get("thought") and set(p) <= {"text", "thoughtSignature"}
        if is_text and parts and "text" in parts[-1] and not parts[-1].get("thought") \
                and "functionCall" not in parts[-1]:
            parts[-1]["text"] += p["text"]
            if "thoughtSignature" in p:
                parts[-1]["thoughtSignature"] = p["thoughtSignature"]
        else:
            parts.append(dict(p))


def _error_message(status: int, body: str) -> LLMError:
    try:
        err = json.loads(body).get("error", {})
    except (json.JSONDecodeError, AttributeError):
        err = {}
    if isinstance(err, list):
        err = err[0].get("error", {}) if err else {}
    text = json.dumps(err, ensure_ascii=False)
    if "API_KEY_INVALID" in text or status in (401, 403):
        return LLMError("Неверный GEMINI_API_KEY. Проверьте ключ в backend/.env.")
    if status == 429:
        return LLMError("Превышен лимит запросов бесплатного Gemini. Подождите минуту и повторите.", retryable=True)
    if status == 404:
        return LLMError("Модель Gemini не найдена. Укажите доступную модель в GEMINI_MODEL в backend/.env.")
    if status >= 500:
        return LLMError(f"Gemini временно недоступен ({status}). Повторите запрос.", retryable=True)
    detail = (err.get("message") or "")[:200] if isinstance(err, dict) else ""
    return LLMError(f"Gemini вернул ошибку {status}. {detail}".strip())


class GeminiProvider:
    def __init__(self, api_key: str, model: str, max_output_tokens: int = 8192, timeout: float = 120,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.api_key = api_key
        self.transport = transport  # для тестов (httpx.MockTransport)
        self.model = model
        self.max_output_tokens = max_output_tokens
        self.timeout = timeout

    def build_request(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": to_gemini_contents(messages),
            "tools": to_gemini_tools(tools),
            "toolConfig": {"functionCallingConfig": {"mode": "AUTO"}},
            "generationConfig": {"maxOutputTokens": self.max_output_tokens, "temperature": 0.2},
        }

    async def stream_turn(
        self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> AsyncIterator[StreamEvent]:
        url = f"{API_BASE}/models/{self.model}:streamGenerateContent"
        body = self.build_request(system, messages, tools)
        parts: list[dict[str, Any]] = []
        finish = ""
        block_reason = ""
        try:
            async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
                async with client.stream("POST", url, params={"alt": "sse"}, json=body,
                                         headers={"x-goog-api-key": self.api_key}) as resp:
                    if resp.status_code != 200:
                        raise _error_message(resp.status_code, (await resp.aread()).decode("utf-8", "replace"))
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        chunk = json.loads(line[5:].strip() or "{}")
                        block_reason = chunk.get("promptFeedback", {}).get("blockReason", block_reason)
                        for cand in chunk.get("candidates", [])[:1]:
                            new = cand.get("content", {}).get("parts", [])
                            for p in new:
                                if "text" in p and not p.get("thought") and p["text"]:
                                    yield TextDelta(p["text"])
                            _merge_parts(parts, new)
                            finish = cand.get("finishReason", finish)
        except httpx.TimeoutException as e:
            raise LLMError("Gemini не ответил вовремя. Повторите запрос.", retryable=True) from e
        except httpx.HTTPError as e:
            raise LLMError("Нет соединения с Gemini. Проверьте интернет на компьютере с backend.", retryable=True) from e

        calls: list[ToolCall] = []
        call_names: dict[str, str] = {}
        for p in parts:
            fc = p.get("functionCall")
            if fc:
                call_id = fc.get("id") or f"call_{uuid.uuid4().hex[:10]}"
                fc["id"] = call_id
                call_names[call_id] = fc["name"]
                calls.append(ToolCall(call_id, fc["name"], fc.get("args") or {}))
        text = "".join(p["text"] for p in parts if "text" in p and not p.get("thought"))

        if block_reason or finish in {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION"}:
            stop = "refusal"
        elif calls:
            stop = "tool_use"
        elif finish == "MAX_TOKENS":
            stop = "max_tokens"
        elif finish == "MALFORMED_FUNCTION_CALL":
            raise LLMError("Модель сформировала некорректный вызов инструмента. Переформулируйте запрос.",
                           retryable=True)
        else:
            stop = "end_turn"
        if not parts and stop == "end_turn":
            raise LLMError("Пустой ответ Gemini. Повторите запрос.", retryable=True)
        block = {"type": GEMINI_BLOCK, "parts": parts or [{"text": ""}], "call_names": call_names}
        yield TurnComplete(assistant_content=[block], tool_calls=calls, stop_reason=stop, text=text)
