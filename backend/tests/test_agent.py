"""Цикл агента с фейковым LLM: цепочка инструментов, стриминг событий, защита подтверждения."""
import asyncio
import json

import pytest

from app.agent import router as agent_router
from app.agent.llm import LLMError, NotConfiguredProvider, TextDelta, ToolCall, TurnComplete
from app.agent.loop import AgentRunner
from app.config import get_settings
from app.tools.bank_tools import REGISTRY


class FakeProvider:
    """Отдаёт заранее заданные ходы. Каждый ход — (текст, [вызовы инструментов])."""

    def __init__(self, turns):
        self.turns = list(turns)
        self.seen_messages = []

    async def stream_turn(self, system, messages, tools):
        self.seen_messages.append(json.loads(json.dumps(messages, default=str)))
        text, calls = self.turns.pop(0)
        for chunk in text.split(" "):
            yield TextDelta(chunk + " ")
        content = [{"type": "text", "text": text}] + [
            {"type": "tool_use", "id": c.id, "name": c.name, "input": c.input} for c in calls
        ]
        yield TurnComplete(content, calls, "tool_use" if calls else "end_turn", text)


def run(runner, text, conv=None):
    async def collect():
        return [ev async for ev in runner.run(text, conv)]
    return asyncio.run(collect())


def payment_turns(cp_id):
    return [
        ("Проверю баланс и найду получателя.", [ToolCall("t1", "get_balance", {}),
                                                ToolCall("t2", "find_counterparty", {"query": "ООО Ромашка"})]),
        ("Создаю платёж.", [ToolCall("t3", "create_payment", {"counterparty_id": cp_id, "amount": 1200,
                                                               "purpose": "Оплата за услуги"})]),
        ("Платёж ждёт вашего подтверждения.\n\nЧто я сделал и почему:\n• проверил баланс", []),
    ]


def test_no_confirmation_tool_for_agent():
    names = set(REGISTRY.tools)
    assert not any("confirm" in n for n in names)
    assert {"get_balance", "find_counterparty", "create_payment", "get_tax_summary", "classify_transaction"} <= names


def test_multi_step_payment_chain_and_token_never_reaches_llm(client):
    before = client.get("/bank/account").json()["primary"]["balance"]
    provider = FakeProvider(payment_turns(cp_id=1))
    runner = AgentRunner(provider, REGISTRY, get_settings())
    events = run(runner, "Оплати счёт ООО Ромашка на 1200 рублей за услуги")

    types = [e["type"] for e in events]
    assert types[0] == "run_started" and types[-1] == "done"
    assert [e["name"] for e in events if e["type"] == "tool_call"] == ["get_balance", "find_counterparty", "create_payment"]
    assert any(e["type"] == "text_delta" for e in events)

    confirm = next(e for e in events if e["type"] == "confirmation_required")
    token = confirm["payment"]["confirm_token"]
    assert confirm["payment"]["status"] == "pending_confirmation"

    create_result = next(e for e in events if e["type"] == "tool_result" and e["name"] == "create_payment")
    assert "confirm_token" not in create_result["output"]
    assert token not in json.dumps(provider.seen_messages, ensure_ascii=False)

    # Деньги не списаны, пока пользователь не нажал «Подтвердить»
    assert client.get("/bank/account").json()["primary"]["balance"] == before
    done = events[-1]
    assert len(done["steps"]) == 3 and all(s["ok"] for s in done["steps"])
    assert "Что я сделал и почему" in done["text"]


def test_tool_errors_are_returned_to_llm_not_raised(client):
    provider = FakeProvider([
        ("", [ToolCall("t1", "create_payment", {"counterparty_id": 1, "amount": 999999, "purpose": "Тест"})]),
        ("Не хватает средств.", []),
    ])
    events = run(AgentRunner(provider, REGISTRY, get_settings()), "Оплати 999999")
    result = next(e for e in events if e["type"] == "tool_result")
    assert result["ok"] is False
    assert result["output"]["error"]["code"] == "insufficient_funds"
    tool_msg = provider.seen_messages[1][-1]["content"][0]
    assert tool_msg["is_error"] is True


def test_invalid_tool_arguments(client):
    provider = FakeProvider([
        ("", [ToolCall("t1", "create_payment", {"counterparty_id": 1, "amount": -5, "purpose": "x"})]),
        ("Ошибка параметров.", []),
    ])
    events = run(AgentRunner(provider, REGISTRY, get_settings()), "?")
    result = next(e for e in events if e["type"] == "tool_result")
    assert result["output"]["error"]["code"] == "invalid_arguments"


def test_conversation_history_is_kept(client):
    provider = FakeProvider([("Привет!", []), ("Снова привет!", [])])
    runner = AgentRunner(provider, REGISTRY, get_settings())
    first = run(runner, "Привет")
    conv = first[0]["conversation_id"]
    run(runner, "Ещё раз", conv)
    assert len(provider.seen_messages[1]) == 3  # user, assistant, user


def test_llm_not_configured_reports_error(client):
    events = run(AgentRunner(NotConfiguredProvider(), REGISTRY, get_settings()), "Сколько на счёте?")
    err = next(e for e in events if e["type"] == "error")
    assert "ANTHROPIC_API_KEY" in err["message"]


def test_llm_failure_rolls_back_history(client):
    class Failing:
        async def stream_turn(self, *a):
            raise LLMError("сбой", retryable=True)
            yield

    runner = AgentRunner(Failing(), REGISTRY, get_settings())
    events = run(runner, "Привет")
    conv = runner.store.get_or_create(events[0]["conversation_id"])
    assert conv.messages == []


@pytest.fixture()
def fake_runner(monkeypatch):
    runner = AgentRunner(FakeProvider(payment_turns(cp_id=1)), REGISTRY, get_settings())
    monkeypatch.setattr(agent_router, "get_runner", lambda: runner)
    return runner


def test_chat_endpoint_streams_ndjson(client, fake_runner):
    with client.stream("POST", "/api/agent/chat", json={"message": "Оплати Ромашке 1200"}) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("application/x-ndjson")
        events = [json.loads(line) for line in r.iter_lines() if line]
    assert events[-1]["type"] == "done"
    confirm = next(e for e in events if e["type"] == "confirmation_required")
    # Подтверждение — отдельный эндпоинт, его вызывает пользователь из UI
    p = confirm["payment"]
    ok = client.post(f"/bank/payments/{p['id']}/confirm", json={"token": p["confirm_token"]})
    assert ok.json()["status"] == "executed"


def test_chat_endpoint_non_stream_fallback(client, fake_runner):
    body = client.post("/api/agent/chat?stream=false", json={"message": "Оплати"}).json()
    assert body["events"][-1]["type"] == "done"


def test_chat_requires_message_or_event(client):
    assert client.post("/api/agent/chat", json={}).status_code == 422
