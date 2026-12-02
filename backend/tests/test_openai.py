"""OpenAI-совместимый провайдер: перевод истории, SSE, tool calls и ошибки."""
import asyncio
import json

import httpx
import pytest

from app.agent.loop import AgentRunner
from app.agent.openai_provider import OPENAI_BLOCK, OpenAIProvider, to_openai_messages, to_openai_tools
from app.config import Settings, get_settings
from app.tools.bank_tools import REGISTRY


def test_tools_and_history_are_openai_compatible():
    tools = to_openai_tools(REGISTRY.schemas())
    assert tools[0]["type"] == "function"
    assert {t["function"]["name"] for t in tools} == set(REGISTRY.tools)

    messages = [
        {"role": "user", "content": "Сколько денег?"},
        {"role": "assistant", "content": [{"type": OPENAI_BLOCK, "text": "Сейчас проверю.", "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "get_balance", "arguments": "{}"}}
        ]}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1", "content": '{"balance":"1,00"}'}]},
    ]
    out = to_openai_messages("ты — банковский агент", messages)
    assert [m["role"] for m in out] == ["system", "user", "assistant", "tool"]
    assert out[2]["tool_calls"][0]["function"]["name"] == "get_balance"
    assert out[3] == {"role": "tool", "tool_call_id": "c1", "content": '{"balance":"1,00"}'}


def _sse(*chunks):
    return "".join(f"data: {json.dumps(c, ensure_ascii=False)}\r\n\r\n" for c in chunks).encode()


def test_full_agent_turn_through_openai_wire_format(client):
    requests = []
    responses = [
        _sse(
            {"choices": [{"delta": {"tool_calls": [
                {"index": 0, "id": "c1", "type": "function",
                 "function": {"name": "get_balance", "arguments": ""}}
            ]}}]},
            {"choices": [{"delta": {"tool_calls": [
                {"index": 0, "function": {"arguments": "{}"}}
            ]}, "finish_reason": "tool_calls"}]},
        ),
        _sse(
            {"choices": [{"delta": {"content": "На счёте "}}]},
            {"choices": [{"delta": {"content": "21 127,83 BYN."}, "finish_reason": "stop"}]},
        ),
    ]

    def handler(request: httpx.Request):
        assert request.headers["Authorization"] == "Bearer test-key"
        assert request.url.path == "/v1/chat/completions"
        requests.append(json.loads(request.content))
        return httpx.Response(200, content=responses[len(requests) - 1],
                              headers={"content-type": "text/event-stream"})

    provider = OpenAIProvider("test-key", "gpt-test", "https://example.com/v1",
                              transport=httpx.MockTransport(handler))
    runner = AgentRunner(provider, REGISTRY, get_settings())

    events = asyncio.run(_collect(runner.run("Что видно по остаткам моих счетов?", None)))

    assert [e["name"] for e in events if e["type"] == "tool_call"] == ["get_balance"]
    assert events[-1]["type"] == "done" and events[-1]["text"] == "На счёте 21 127,83 BYN."
    assert "".join(e["text"] for e in events if e["type"] == "text_delta") == "На счёте 21 127,83 BYN."
    second = requests[1]["messages"]
    assert second[2]["tool_calls"][0]["id"] == "c1"
    assert second[3] == {"role": "tool", "tool_call_id": "c1",
                         "content": second[3]["content"]}


def test_openai_region_error_is_explained(client):
    def handler(request):
        return httpx.Response(403, json={"error": {"message": "Country, region, or territory not supported"}})
    provider = OpenAIProvider("bad", "gpt-test", transport=httpx.MockTransport(handler))
    runner = AgentRunner(provider, REGISTRY, get_settings())

    events = asyncio.run(_collect(runner.run("Привет", None)))
    err = next(e for e in events if e["type"] == "error")
    assert "региона" in err["message"] and not err["retryable"]


def test_provider_selection_prefers_explicit_and_openai_key():
    assert Settings(_env_file=None, openai_api_key="o").resolved_llm_provider == "openai"
    assert Settings(_env_file=None, openai_api_key="o", gemini_api_key="g").resolved_llm_provider == "openai"
    assert Settings(_env_file=None, openai_api_key="o", gemini_api_key="g",
                    llm_provider="gemini").resolved_llm_provider == "gemini"
    assert Settings(_env_file=None, anthropic_api_key="a", gemini_api_key="g").resolved_llm_provider == "anthropic"


@pytest.mark.parametrize(("base_url", "key", "auth"), [
    ("http://127.0.0.1:1234/v1", "", None),
    ("https://gateway.example/v1", "gateway-key", "Bearer gateway-key"),
])
def test_compatible_provider_sends_only_its_own_credentials(monkeypatch, base_url, key, auth):
    from app.agent import router

    def handler(request):
        assert str(request.url) == f"{base_url}/chat/completions"
        assert request.headers.get("Authorization") == auth
        assert json.loads(request.content)["model"] == "test-model"
        return httpx.Response(200, content=_sse({"choices": [{"delta": {"content": "Готово"}, "finish_reason": "stop"}]}))

    settings = Settings(
        _env_file=None, llm_provider="compatible", compatible_base_url=base_url,
        compatible_api_key=key, compatible_model="test-model", openai_api_key="openai-key",
    )
    monkeypatch.setattr(router, "get_settings", lambda: settings)
    provider = router.make_provider()
    provider.transport = httpx.MockTransport(handler)
    result = asyncio.run(_collect(provider.stream_turn("system", [], [])))
    assert result[-1].text == "Готово"


def test_invalid_explicit_provider_does_not_fall_back_to_cloud():
    for provider, url in [
        ("typo", ""),
        ("compatible", "http://gateway.example/v1"),
        ("compatible", "https://gateway.example/v1"),
    ]:
        settings = Settings(
            _env_file=None, llm_provider=provider, compatible_base_url=url,
            compatible_model="test-model", openai_api_key="openai-key",
        )
        assert not settings.llm_configured


def test_ollama_uses_loopback_without_cloud_key(monkeypatch):
    from app.agent import router

    settings = Settings(_env_file=None, llm_provider="ollama", openai_api_key="cloud-key")
    monkeypatch.setattr(router, "get_settings", lambda: settings)
    provider = router.make_provider()

    assert provider.base_url == "http://127.0.0.1:11434/v1"
    assert provider.model == "qwen3:8b"
    assert provider.api_key == "ollama"
    assert provider.build_request("", [], [])["reasoning_effort"] == "none"


def test_missing_local_model_is_reported_as_ollama(client):
    from app.agent.openai_provider import OLLAMA_BASE_URL

    transport = httpx.MockTransport(lambda request: httpx.Response(404))
    provider = OpenAIProvider("ollama", "qwen3:8b", OLLAMA_BASE_URL, transport=transport)
    runner = AgentRunner(provider, REGISTRY, get_settings())

    events = asyncio.run(_collect(runner.run("Привет", None)))
    error = next(event for event in events if event["type"] == "error")
    assert "Ollama" in error["message"] and "qwen3:8b" in error["message"]


async def _collect(iterator):
    return [ev async for ev in iterator]
