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


def test_short_recipient_name_requires_choice_before_draft(client):
    provider = FakeProvider([
        ("", [ToolCall("draft", "create_payment", {
            "counterparty_id": 1, "amount": 1000, "purpose": "Перевод средств",
        }), ToolCall("search", "find_counterparty", {"query": "Ромашка"})]),
    ])
    runner = AgentRunner(provider, REGISTRY, get_settings())
    events = run(runner, "Оплати Ромашке 1000 рублей")
    assert [event["name"] for event in events if event["type"] == "tool_call"] == ["find_counterparty"]
    assert not any(event["type"] == "confirmation_required" for event in events)
    assert "ООО «Ромашка»" in events[-1]["text"]
    assert "ООО «Ромашка-Плюс»" in events[-1]["text"]


def test_transfer_to_short_alpha_includes_bank_from_history(client):
    runner = AgentRunner(FakeProvider([]), REGISTRY, get_settings())
    first = run(runner, "переведи теперь 300 Бун альфе")
    assert [ev["type"] for ev in first] == ["run_started", "done"]
    assert "Альфа-Банк" in first[-1]["text"] and "Альфа Дизайн" in first[-1]["text"]
    second = run(runner, "альфе банку", first[-1]["conversation_id"])
    assert "УНП и IBAN банка" in second[-1]["text"]
    assert not any(ev["type"] == "confirmation_required" for ev in second)


def test_switch_from_bank_to_design_opens_confirmation(client):
    runner = AgentRunner(FakeProvider([]), REGISTRY, get_settings())
    first = run(runner, "переведи 300 рублей альфе")
    conv = first[-1]["conversation_id"]
    bank = run(runner, "зао", conv)
    assert "УНП и IBAN" in bank[-1]["text"]
    assert not any(e["type"] == "confirmation_required" for e in bank)
    choice = run(runner, "тогда дизайну", conv)
    cards = [e["payment"] for e in choice if e["type"] == "confirmation_required"]
    assert len(cards) == 1
    assert (cards[0]["amount"], cards[0]["counterparty"]["unp"], cards[0]["status"]) == (300, "193456789", "draft")


@pytest.mark.parametrize("legacy", [False, True])
def test_savings_command_opens_own_account_draft(client, db, legacy):
    from sqlalchemy import select
    from app.models import Account

    savings = db.scalar(select(Account).where(Account.title == "Накопительный счёт"))
    if legacy:
        savings.number = "BY63ALFA30142E47610020270000"
        db.commit()
    before = client.get("/bank/account").json()
    runner = AgentRunner(FakeProvider([]), REGISTRY, get_settings())
    events = run(runner, "скинь 500 Бун на накопления")
    assert [ev["name"] for ev in events if ev["type"] == "tool_call"] == ["prepare_savings"]
    cards = [ev["payment"] for ev in events if ev["type"] == "confirmation_required"]
    assert len(cards) == 1
    assert (cards[0]["amount"], cards[0]["status"]) == (500, "draft")
    assert cards[0]["counterparty"]["iban"] == savings.number
    assert cards[0]["counterparty"]["name"] == "Накопительный счёт"
    assert client.get("/bank/account").json()["accounts"] == before["accounts"]


@pytest.mark.parametrize("command", [
    "переведи Ромашке 20000 бун за услуги",
    "Переведи 20000 Ромашке за услуги",
    "Переведи 20 000 BYN на счёт Ромашке за услуги",
])
@pytest.mark.parametrize("reply", ["191234567", "УНП: 191234567", "Ооо ромашка", 'ООО «Ромашка»'])
def test_new_transfer_keeps_amount_and_purpose(client, command, reply):
    runner = AgentRunner(FakeProvider([]), REGISTRY, get_settings())
    before = client.get("/bank/account").json()["primary"]["balance"]
    first = run(runner, command)
    assert ["Ромашка" in first[-1]["text"], "Ромашка-Плюс" in first[-1]["text"]] == [True, True]
    assert not any(event["type"] == "confirmation_required" for event in first)
    picked = run(runner, reply, first[-1]["conversation_id"])
    cards = [event["payment"] for event in picked if event["type"] == "confirmation_required"]
    assert len(cards) == 1
    assert (cards[0]["amount"], cards[0]["purpose"], cards[0]["status"]) == (20_000, "за услуги", "draft")
    assert cards[0]["counterparty"]["unp"] == "191234567"
    assert client.get("/bank/account").json()["primary"]["balance"] == before


@pytest.mark.parametrize(("reply", "amount"), [("оставь 5000", 5000), ("как обычно", 1600), ("выбери 1600", 1600)])
@pytest.mark.parametrize("command", [
    "переведи зарплату Насте 5000",
    "переведи 5000 насте с подписью зарплата",
    "переведи Насте 5000 рублей",
    "переведи насте 5000",
])
def test_payroll_requires_amount_choice_and_creates_unsigned_draft(client, reply, amount, command):
    runner = AgentRunner(FakeProvider([]), REGISTRY, get_settings())
    before = client.get("/bank/account").json()["primary"]["balance"]
    first = run(runner, command)
    conv = first[-1]["conversation_id"]
    assert "Анастасия Синяк" in first[-1]["text"]
    assert "1 600,00 BYN" in first[-1]["text"] and "5 000,00 BYN" in first[-1]["text"]
    assert not any(event["type"] == "confirmation_required" for event in first)

    unclear = run(runner, "да", conv)
    assert "Какую сумму выбрать" in unclear[-1]["text"]
    assert not any(event["type"] == "confirmation_required" for event in unclear)

    confirmed = run(runner, reply, conv)
    cards = [event["payment"] for event in confirmed if event["type"] == "confirmation_required"]
    assert len(cards) == 1
    assert (cards[0]["amount"], cards[0]["purpose"], cards[0]["status"]) == (amount, "Заработная плата", "draft")
    assert cards[0]["counterparty"]["name"] == "Анастасия Синяк"
    assert client.get("/bank/account").json()["primary"]["balance"] == before


@pytest.mark.parametrize("question", ["Покажи зарплаты", "Кто мои работники?", "Какие у меня работники?", "какие зарплаты", "мои работники", "мои сотрудники"])
def test_payroll_lists_six_employees(client, question):
    runner = AgentRunner(FakeProvider([]), REGISTRY, get_settings())
    events = run(runner, question)
    rows = [line for line in events[-1]["text"].splitlines() if line.startswith("• ")]
    assert len(rows) == 6
    assert any("Алишер Тагирович" in row for row in rows)
    assert not any(event["type"] == "confirmation_required" for event in events)


def test_salary_followup_uses_saved_recipient_and_lists_unpaid_employees(client, otp_sender):
    from test_payments import confirm, request_code

    runner = AgentRunner(FakeProvider([]), REGISTRY, get_settings())
    first = run(runner, "Переведи Алишеру 2000")
    conv = first[-1]["conversation_id"]
    reply = run(runner, "Переведи 1500", conv)
    payment = next(event["payment"] for event in reply if event["type"] == "confirmation_required")
    assert payment["counterparty"]["name"] == "Алишер Тагирович"
    assert payment["amount"] == 1500

    question = "Кому надо переводить зарплату?"
    assert "Алишер Тагирович" in run(runner, question, conv)[-1]["text"]
    request_code(client, payment, otp_sender)
    assert confirm(client, payment, otp_sender).status_code == 200
    report = run(runner, question, conv)[-1]["text"]
    assert "12.2026" in report and "Алишер Тагирович" not in report
    assert "Анастасия Синяк" in report


def test_salary_shortfall_explains_balance_before_future_expenses(client, db):
    from app.mock_bank.service import primary_account

    primary_account(db).balance_minor = 2_400_000
    db.commit()
    runner = AgentRunner(FakeProvider([]), REGISTRY, get_settings())
    first = run(runner, "Переведи Алишеру 25000")
    answer = run(runner, "оставь 25000", first[-1]["conversation_id"])[-1]["text"]
    assert answer.startswith("На счёте 24")
    assert "Не хватает 1" in answer.splitlines()[0]
    assert "В ближайшие 60 дней" in answer
    assert "Сейчас можно оплатить" in answer


@pytest.mark.parametrize(("surname", "name"), [
    ("овечкину", "Александр Овечкин"),
    ("пистолетову", "Александр Пистолетов"),
])
def test_salary_recipient_choice_keeps_requested_amount(client, surname, name):
    runner = AgentRunner(FakeProvider([]), REGISTRY, get_settings())
    first = run(runner, "переведи 1500 александру")
    conv = first[-1]["conversation_id"]
    assert "Ответь фамилией" in first[-1]["text"]
    choice = run(runner, surname, conv)
    assert name in choice[-1]["text"] and "1 500,00 BYN" in choice[-1]["text"]
    assert not any(event["type"] == "confirmation_required" for event in choice)
    final = run(runner, "оставь 1500", conv)
    draft = next(event["payment"] for event in final if event["type"] == "confirmation_required")
    assert draft["amount"] == 1500 and draft["counterparty"]["name"] == name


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
    assert confirm["payment"]["status"] == "draft"

    create_result = next(e for e in events if e["type"] == "tool_result" and e["name"] == "create_payment")
    assert "confirm_token" not in create_result["output"]
    assert token not in json.dumps(provider.seen_messages, ensure_ascii=False)

    # Деньги не списаны, пока пользователь не нажал «Подтвердить»
    assert client.get("/bank/account").json()["primary"]["balance"] == before
    done = events[-1]
    assert len(done["steps"]) == 3 and all(s["ok"] for s in done["steps"])
    assert "Что я сделал и почему" in done["text"]


@pytest.mark.parametrize("query", ['ЗАО "Альфа-Банк"', "альфа банка"])
def test_bank_in_history_is_found_without_payment_details(db, query):
    from app.tools.registry import ToolContext

    ctx = ToolContext(db=db, settings=get_settings(), conversation_id="unit")
    result = REGISTRY.execute(ctx, "find_counterparty", {"query": query})
    assert result.ok
    assert result.data["matches"] == []
    assert result.data["history_match"] == {
        "name": "ЗАО «Альфа-Банк»", "has_payment_details": False,
    }
    found = REGISTRY.execute(ctx, "find_transaction", {"query": query})
    assert found.ok
    assert found.data["items"]
    assert {row["counterparty"] for row in found.data["items"]} == {"ЗАО «Альфа-Банк»"}
    draft = REGISTRY.execute(ctx, "create_payment", {
        "counterparty_id": 0, "amount": 10, "purpose": "За шаву",
    })
    assert not draft.ok
    assert draft.ui_event is None


def test_explicit_requisites_request_uses_history_even_without_llm(db):
    runner = AgentRunner(FakeProvider([]), REGISTRY, get_settings())
    events = run(runner, 'Найди реквизиты ЗАО "Альфа-Банк".')
    assert [event["type"] for event in events] == ["run_started", "tool_call", "tool_result", "done"]
    assert "ЗАО «Альфа-Банк» есть в выписке" in events[-1]["text"]
    assert "УНП и IBAN" in events[-1]["text"]


def test_find_transaction_prepares_draft_from_real_source(db):
    from app.tools.registry import ToolContext

    ctx = ToolContext(db=db, settings=get_settings(), conversation_id="unit")
    found = REGISTRY.execute(ctx, "find_transaction", {
        "query": "ООО Альфа", "date_from": "2026-11-01", "date_to": "2026-11-30",
    })
    assert found.ok, found.data
    assert found.data["items"] and "source" in found.data["items"][0]
    prepared = REGISTRY.execute(ctx, "prepare_payment_from_transaction",
                                {"transaction_id": found.data["items"][0]["id"]})
    assert prepared.ok, prepared.data
    assert prepared.ui_event["type"] == "confirmation_required"
    assert prepared.data["document"]["status"] == "Черновик"
    assert "confirm_token" not in prepared.data["payment"]

    changed = REGISTRY.execute(ctx, "fill_document", {
        "document_id": prepared.data["document"]["id"], "amount": 999,
    })
    assert changed.ok, changed.data
    assert changed.ui_event["type"] == "draft_updated"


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


@pytest.mark.parametrize("question", ["Какой сейчас год?", "Какая сегодня дата?"])
def test_current_date_uses_server_clock(client, question):
    runner = AgentRunner(NotConfiguredProvider(), REGISTRY, get_settings())
    response = next(event for event in run(runner, question) if event["type"] == "done")
    assert response["text"] == "Сегодня 02.12.2026."


@pytest.mark.parametrize("question", ["Мои счета", "Покажи баланс на счетах", "Сколько у меня денег на счёте?"])
def test_account_questions_use_current_bank_balances(client, question):
    from app.services.money import fmt_byn, to_minor

    accounts = client.get("/bank/account").json()["accounts"]
    events = run(AgentRunner(NotConfiguredProvider(), REGISTRY, get_settings()), question)
    result = next(event for event in events if event["type"] == "tool_result")
    assert result["output"]["accounts"] == accounts
    assert all(f"{account['title']} — {fmt_byn(to_minor(account['balance']))}" in events[-1]["text"]
               for account in accounts)


def test_llm_not_configured_reports_error(client):
    events = run(AgentRunner(NotConfiguredProvider(), REGISTRY, get_settings()), "Составь прогноз денежных потоков")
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


def test_chat_endpoint_streams_ndjson(client, fake_runner, otp_sender):
    with client.stream("POST", "/api/agent/chat", json={"message": "Оплати Ромашке 1200"}) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("application/x-ndjson")
        events = [json.loads(line) for line in r.iter_lines() if line]
    assert events[-1]["type"] == "done"
    confirm = next(e for e in events if e["type"] == "confirmation_required")
    # Подтверждение — отдельный эндпоинт, его вызывает пользователь из UI
    p = confirm["payment"]
    assert client.post(f"/bank/payments/{p['id']}/send-code").status_code == 200
    ok = client.post(f"/bank/payments/{p['id']}/confirm",
                     json={"token": p["confirm_token"], "otp": otp_sender["code"]})
    assert ok.json()["status"] == "executed"


def test_chat_endpoint_non_stream_fallback(client, fake_runner):
    body = client.post("/api/agent/chat?stream=false", json={"message": "Оплати"}).json()
    assert body["events"][-1]["type"] == "done"


def test_chat_requires_message_or_event(client):
    assert client.post("/api/agent/chat", json={}).status_code == 422


def test_risky_first_transfer_waits_for_explicit_yes_or_no(client, db, otp_sender):
    from sqlalchemy import func, select

    from app.models import Payment

    runner = AgentRunner(NotConfiguredProvider(), REGISTRY, get_settings())
    request = "Переведи 120 BYN ООО «Меридиан Старт» за услуги"
    before = client.get("/bank/account").json()["primary"]["balance"]

    warning = run(runner, request)
    assert "2,1 из 5" in warning[-1]["text"]
    assert "работает с 02.08.2026 (4 мес.)" in warning[-1]["text"]
    assert all(event["type"] != "confirmation_required" for event in warning)
    assert db.scalar(select(func.count()).select_from(Payment)) == 0

    conversation_id = warning[-1]["conversation_id"]
    assert "Ответь «да» или «нет»" in run(runner, "наверное", conversation_id)[-1]["text"]
    assert "Черновик не создан" in run(runner, "нет", conversation_id)[-1]["text"]
    assert db.scalar(select(func.count()).select_from(Payment)) == 0

    run(runner, request, conversation_id)
    accepted = run(runner, "да", conversation_id)
    draft = next(event["payment"] for event in accepted if event["type"] == "confirmation_required")
    assert draft["amount"] == 120
    assert draft["purpose"] == "за услуги"
    assert draft["counterparty"]["unp"] == "199004001"
    assert draft["status"] == "draft"
    assert not otp_sender
    assert client.get("/bank/account").json()["primary"]["balance"] == before

    from test_payments import confirm, request_code

    request_code(client, draft, otp_sender)
    assert confirm(client, draft, otp_sender).status_code == 200
    subsequent = run(runner, request, conversation_id)
    assert any(event["type"] == "confirmation_required" for event in subsequent)


def test_new_supplier_tenure_and_rating_have_separate_effects(client):
    runner = AgentRunner(NotConfiguredProvider(), REGISTRY, get_settings())
    young = run(runner, "Переведи 120 BYN ООО «Рубеж Снаб» за услуги")
    assert "4,2 из 5" in young[-1]["text"]
    assert "компания работает меньше года" in young[-1]["text"]
    assert all(event["type"] != "confirmation_required" for event in young)

    established = run(runner, "Переведи 120 BYN ООО «Горизонт Сервис» за услуги")
    draft = next(event["payment"] for event in established if event["type"] == "confirmation_required")
    assert "4,7 из 5" in draft["counterparty_checks"][0]["warning"]
    assert draft["counterparty_checks"][0]["status"] == "none_found"


def test_model_cannot_create_risky_draft_before_user_agrees(client, db):
    from sqlalchemy import select

    from app.models import Counterparty, Payment

    supplier_id = db.scalar(select(Counterparty.id).where(Counterparty.unp == "199004001"))
    provider = FakeProvider([
        ("", [ToolCall("draft", "create_payment", {
            "counterparty_id": supplier_id, "amount": 120, "purpose": "Доставка",
        })]),
    ])
    runner = AgentRunner(provider, REGISTRY, get_settings())
    events = run(runner, "Оплати счёт ООО Меридиан Старт на 120 рублей за доставку")
    assert "риск повышен" in events[-1]["text"]
    assert not any(event["type"] == "confirmation_required" for event in events)
    assert db.scalar(select(Payment.id)) is None


@pytest.mark.parametrize("message", [
    "напиши тернарный поиск с++",
    "напиши мне тернарный поиск с c++",
    "Пожалуйста, реализуй бинарный поиск",
    "Write a script in Python",
])
def test_programming_requests_are_redirected_before_model_and_tools(message, db):
    runner = AgentRunner(FakeProvider([]), REGISTRY, get_settings())
    events = run(runner, message)
    assert [event["type"] for event in events] == ["run_started", "done"]
    assert "Что нужно по банку?" in events[-1]["text"]


def test_payment_code_question_still_reaches_model(db):
    provider = FakeProvider([("Код можно запросить в карточке платежа.", [])])
    runner = AgentRunner(provider, REGISTRY, get_settings())
    events = run(runner, "Напиши код подтверждения платежа")
    assert provider.seen_messages
    assert "карточке платежа" in events[-1]["text"]


def test_contextual_routing_uses_history_and_rejects_unrelated_requests(client):
    class IntentProvider(FakeProvider):
        async def stream_turn(self, system, messages, tools):
            import json

            assert not tools
            payload = json.loads(messages[-1]["content"])
            if payload["message"] == "А на накопительном?":
                assert any(item["text"] == "Чё у меня по деньгам?" for item in payload["recent"])
            async for event in super().stream_turn(system, messages, tools):
                yield event

    provider = IntentProvider([("balance", []), ("outside", []), ("balance", [])])
    runner = AgentRunner(provider, REGISTRY, get_settings(), route_requests=True)
    first = run(runner, "Чё у меня по деньгам?")
    conv_id = first[-1]["conversation_id"]
    rejected = run(runner, "Сочини куплет про банковский дождь", conv_id)
    continued = run(runner, "А на накопительном?", conv_id)
    assert [event["type"] for event in rejected] == ["run_started", "done"]
    assert "Могу помочь с банковскими" in rejected[-1]["text"]
    assert next(event for event in continued if event["type"] == "tool_call")["name"] == "get_balance"
