"""Провайдер Gemini: схема инструментов, перевод истории, разбор SSE и полный ход агента (без сети)."""
import asyncio
import json

import httpx

from app.agent.gemini_provider import GeminiProvider, to_gemini_contents, to_gemini_tools
from app.agent.loop import AgentRunner
from app.config import Settings, get_settings
from app.tools.bank_tools import REGISTRY

ALLOWED = {"type", "description", "properties", "required", "enum", "items", "minimum", "maximum", "nullable"}


def _keys(node, acc):
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "properties":
                for p in v.values():
                    _keys(p, acc)
            else:
                acc.add(k)
                _keys(v, acc)
    elif isinstance(node, list):
        for v in node:
            _keys(v, acc)
    return acc


def test_tool_schemas_use_only_gemini_supported_keywords():
    decls = to_gemini_tools(REGISTRY.schemas())[0]["functionDeclarations"]
    assert {d["name"] for d in decls} == set(REGISTRY.tools)
    used = set()
    for d in decls:
        _keys(d.get("parameters", {}), used)
    assert used <= ALLOWED, used - ALLOWED
    lt = next(d for d in decls if d["name"] == "list_transactions")["parameters"]["properties"]
    assert lt["direction"] == {"type": "string", "enum": ["in", "out"], "nullable": True,
                               "description": lt["direction"]["description"]}


def test_history_conversion_keeps_model_parts_and_names_function_responses():
    parts = [{"functionCall": {"id": "c1", "name": "get_balance", "args": {}}, "thoughtSignature": "sig"}]
    messages = [
        {"role": "user", "content": "Сколько денег?"},
        {"role": "assistant", "content": [{"type": "gemini_content", "parts": parts, "call_names": {"c1": "get_balance"}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1", "content": '{"balance": "1,00"}'}]},
    ]
    contents = to_gemini_contents(messages)
    assert [c["role"] for c in contents] == ["user", "model", "user"]
    assert contents[1]["parts"] == parts  # thoughtSignature возвращается модели без изменений
    fr = contents[2]["parts"][0]["functionResponse"]
    assert fr == {"id": "c1", "name": "get_balance", "response": {"output": {"balance": "1,00"}}}


def _sse(*chunks):
    return "".join(f"data: {json.dumps(c, ensure_ascii=False)}\r\n\r\n" for c in chunks).encode()


def test_full_agent_turn_through_gemini_wire_format(client):
    requests = []
    responses = [
        _sse({"candidates": [{"content": {"role": "model", "parts": [
            {"functionCall": {"name": "get_balance", "args": {}}, "thoughtSignature": "abc"}]},
            "finishReason": "STOP"}]}),
        _sse({"candidates": [{"content": {"role": "model", "parts": [{"text": "На счёте "}]}}]},
             {"candidates": [{"content": {"role": "model", "parts": [{"text": "21 127,83 BYN."}]},
                              "finishReason": "STOP"}]}),
    ]

    def handler(request: httpx.Request):
        assert request.headers["x-goog-api-key"] == "test-key"
        assert request.url.params["alt"] == "sse"
        requests.append(json.loads(request.content))
        return httpx.Response(200, content=responses[len(requests) - 1],
                              headers={"content-type": "text/event-stream"})

    provider = GeminiProvider("test-key", "gemini-test", transport=httpx.MockTransport(handler))
    runner = AgentRunner(provider, REGISTRY, get_settings())

    async def collect():
        return [ev async for ev in runner.run("Что видно по остаткам моих счетов?", None)]
    events = asyncio.run(collect())

    assert [e["name"] for e in events if e["type"] == "tool_call"] == ["get_balance"]
    assert events[-1]["type"] == "done" and events[-1]["text"] == "На счёте 21 127,83 BYN."
    assert "".join(e["text"] for e in events if e["type"] == "text_delta") == "На счёте 21 127,83 BYN."
    # второй запрос: вызов модели с подписью + ответ инструмента с тем же id и именем
    second = requests[1]["contents"]
    assert second[1]["parts"][0]["thoughtSignature"] == "abc"
    call_id = second[1]["parts"][0]["functionCall"]["id"]
    fr = second[2]["parts"][0]["functionResponse"]
    assert fr["id"] == call_id and fr["name"] == "get_balance" and "output" in fr["response"]


def test_gemini_errors_become_user_messages(client):
    def handler(request):
        return httpx.Response(400, json={"error": {"code": 400, "status": "INVALID_ARGUMENT",
                                                   "details": [{"reason": "API_KEY_INVALID"}]}})
    provider = GeminiProvider("bad", "gemini-test", transport=httpx.MockTransport(handler))
    runner = AgentRunner(provider, REGISTRY, get_settings())

    async def collect():
        return [ev async for ev in runner.run("Привет", None)]
    events = asyncio.run(collect())
    err = next(e for e in events if e["type"] == "error")
    assert "GEMINI_API_KEY" in err["message"] and not err["retryable"]


def test_provider_selection_by_keys():
    assert Settings(_env_file=None, gemini_api_key="g").resolved_llm_provider == "gemini"
    assert Settings(_env_file=None, anthropic_api_key="a").resolved_llm_provider == "anthropic"
    assert Settings(_env_file=None, anthropic_api_key="a", gemini_api_key="g",
                    llm_provider="gemini").resolved_llm_provider == "gemini"
    assert Settings(_env_file=None).llm_configured is False
