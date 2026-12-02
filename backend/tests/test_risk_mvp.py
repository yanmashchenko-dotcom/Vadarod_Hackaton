from decimal import Decimal

import pytest

from test_payments import balance, confirm, create, request_code


def test_tax_reserve_requires_otp_and_transfers_between_own_accounts(client, otp_sender):
    current = client.get("/bank/account").json()
    suggestion = client.get("/bank/tax-reserve").json()[0]
    expected = Decimal(str(suggestion["income"])) * Decimal(suggestion["rate_percent"]) / 100
    assert abs(float(expected) - suggestion["amount"]) <= 0.005001
    endpoint = f"/bank/tax-reserve/{suggestion['transaction_id']}/draft"
    draft = client.post(endpoint).json()
    assert draft["status"] == "draft"
    assert client.post(endpoint).json()["id"] == draft["id"]
    assert balance(client) == current["primary"]["balance"]
    assert draft["receipt"] is None
    request_code(client, draft, otp_sender)
    signed = confirm(client, draft, otp_sender).json()
    assert signed["status"] == "executed"
    after = client.get("/bank/account").json()
    reserve = next(a for a in after["accounts"] if a["title"] == "Налоговая копилка")
    assert reserve["balance"] == suggestion["amount"]
    assert after["total"] == current["total"]
    tx = client.get(f"/bank/transactions/{signed['transaction_id']}").json()
    assert tx["category"] == "own_transfer" and tx["tax_effect"] == 0
    assert "Mock API" in tx["source"]
    assert client.post(endpoint).status_code == 409
    assert signed["receipt"]["payment_id"] == signed["id"]


def test_partial_payment_requires_new_confirmation_and_receipt_matches_amount(client, otp_sender):
    before = balance(client)
    draft = create(client, amount="24000")
    risk = draft["risk"]
    assert 0 < risk["can_pay_now"] < draft["amount"]
    assert risk["shortfall"] > 0
    sent = client.post(f"/bank/payments/{draft['id']}/send-code")
    assert sent.status_code == 409
    assert sent.json()["error"]["code"] == "cash_gap"
    assert not otp_sender
    url = f"/bank/payments/{draft['id']}/partial"
    assert client.post(url, json={"token": "wrong-token"}).status_code == 403
    result = client.post(url, json={"token": draft["confirm_token"]})
    assert result.status_code == 200, result.text
    adjusted = result.json()
    assert adjusted["id"] == draft["id"]
    assert adjusted["amount"] == risk["can_pay_now"]
    assert adjusted["deferred_amount"] == risk["remaining"]
    assert adjusted["confirm_token"] != draft["confirm_token"]
    assert balance(client) == before
    request_code(client, adjusted, otp_sender)
    assert confirm(client, draft, otp_sender).status_code == 403
    assert client.post(url, json={"token": adjusted["confirm_token"]}).status_code == 409
    signed = confirm(client, adjusted, otp_sender).json()
    receipt = signed["receipt"]
    assert receipt["amount"] == adjusted["amount"]
    assert receipt["transaction_id"] == signed["transaction_id"]
    assert "частичную оплату" in receipt["reason"]
    assert balance(client) == round(before - adjusted["amount"], 2)
    audit = client.get("/api/audit").json()
    confirmation = next(row for row in audit if row["action"] == "payment.confirmed")
    assert confirmation["details"]["receipt"] == receipt


def test_batch_exclusion_single_otp_and_overlapping_drafts(client, db, otp_sender):
    from datetime import timedelta

    from app import clock
    from app.mock_bank import serializers, service

    today = clock.today()
    start = today - timedelta(days=6)
    before = balance(client)
    original = client.get("/bank/invoices", params={"date_from": start, "date_to": today}).json()
    assert len(original) == 3
    assert any("Вектор" in item["counterparty"]["name"] for item in original)
    p = service.prepare_batch(db, start, today, ["ООО Вектор"], None)
    draft = serializers.payment_out(db, p, with_token=True).model_dump(mode="json")
    other = service.prepare_batch(db, start, today, ["ООО Вектор"], None)
    duplicate = serializers.payment_out(db, other, with_token=True).model_dump(mode="json")
    assert len(draft["invoices"]) == 2 and draft["amount"] == 1850
    assert balance(client) == before
    assert client.post(f"/bank/payments/{draft['id']}/confirm", json={
        "otp": "000000", "token": draft["confirm_token"],
    }).status_code == 409
    request_code(client, draft, otp_sender)
    signed = confirm(client, draft, otp_sender)
    assert signed.status_code == 200, signed.text
    assert len(signed.json()["receipt"]["transaction_ids"]) == 2
    assert balance(client) == before - 1850
    request_code(client, duplicate, otp_sender)
    assert confirm(client, duplicate, otp_sender).status_code == 409
    assert balance(client) == before - 1850
    remaining = client.get("/bank/invoices", params={"date_from": start, "date_to": today}).json()
    assert len(remaining) == 1 and "Вектор" in remaining[0]["counterparty"]["name"]


def test_savings_release_updates_two_accounts_after_signature(client, db, otp_sender):
    from app.mock_bank import serializers, service

    before = client.get("/bank/account").json()
    deposit = service.prepare_savings(db, "deposit", 50000, None)
    draft = serializers.payment_out(db, deposit, with_token=True).model_dump(mode="json")
    assert balance(client) == before["primary"]["balance"]
    request_code(client, draft, otp_sender)
    assert confirm(client, draft, otp_sender).status_code == 200
    assert balance(client) == before["primary"]["balance"] - 500
    withdraw = service.prepare_savings(db, "withdraw", 50000, None)
    draft_again = serializers.payment_out(db, withdraw, with_token=True).model_dump(mode="json")
    request_code(client, draft_again, otp_sender)
    assert confirm(client, draft_again, otp_sender).status_code == 200
    assert client.get("/bank/account").json()["total"] == before["total"]
    assert balance(client) == before["primary"]["balance"]


def test_annual_report_excludes_explicit_personal_spending_and_explains_missing_documents(db):
    from app import clock
    from app.config import get_settings
    from app.mock_bank import service
    from app.tools.bank_tools import REGISTRY
    from app.tools.registry import ToolContext

    context = ToolContext(db, get_settings(), None)
    params = {"year": clock.today().year}
    before = REGISTRY.execute(context, "annual_report", params)
    office = service.search_counterparties(db, "ООО Офис Сервис")
    supplier = office[1][office[0].matches[0].id]
    tx = service.record_transaction(
        db, account=service.primary_account(db), direction="out", amount_minor=1500,
        purpose="Кофе — личная покупка", booked_at=clock.now(), counterparty=supplier,
    )
    after = REGISTRY.execute(context, "annual_report", params)
    assert tx.category == "personal_withdrawal"
    assert after.ok
    assert after.data["transactions"] == before.data["transactions"] + 1
    assert after.data["business_result_byn"] == before.data["business_result_byn"]
    assert "Оригиналы договоров" in after.data["gap"]
    assert after.data["documents"]


def test_risky_recipient_is_flagged_on_card(client):
    match = client.get("/bank/counterparties", params={"q": "ООО Ромашка-Плюс"}).json()["matches"][0]
    draft = client.post("/bank/payments", json={"counterparty_id": match["id"], "amount": 100,
                                               "purpose": "Оплата услуг"}).json()
    assert draft["status"] == "draft"
    assert draft["counterparty_checks"][0]["status"] == "high"
    assert "задолженность" in draft["counterparty_checks"][0]["warning"]


def test_cash_gap_rechecks_at_signature_and_requires_fresh_code_for_partial(client, otp_sender):
    before = balance(client)
    first = create(client, amount="3500.00")
    second = create(client, amount="3500.00")
    request_code(client, second, otp_sender)
    old_code = dict(otp_sender)
    request_code(client, first, otp_sender)
    assert confirm(client, first, otp_sender).status_code == 200

    blocked = confirm(client, second, old_code)
    assert blocked.status_code == 409, blocked.text
    error = blocked.json()["error"]
    assert error["code"] == "cash_gap"
    risk = error["details"]["risk"]
    assert risk["shortfall"] > 0 and risk["deferred_date"] == "2026-12-31"
    assert balance(client) == before - 3500
    assert client.get(f"/bank/payments/{second['id']}").json()["risk"] == risk

    changed = client.post(f"/bank/payments/{second['id']}/partial", json={"token": second["confirm_token"]})
    assert changed.status_code == 200, changed.text
    adjusted = changed.json()
    assert adjusted["deferred_date"] == risk["deferred_date"]
    assert confirm(client, adjusted, old_code).status_code == 409
    request_code(client, adjusted, otp_sender)
    assert confirm(client, adjusted, otp_sender).status_code == 200
    assert balance(client) == round(before - 3500 - adjusted["amount"], 2)


def test_chat_creates_and_signs_one_salary_batch_with_exclusions(client, db, otp_sender):
    from app.agent.llm import NotConfiguredProvider
    from app.agent.loop import AgentRunner
    from app.config import get_settings
    from app.mock_bank.service import primary_account
    from app.tools.bank_tools import REGISTRY
    from test_agent import run

    primary_account(db).balance_minor = 10_000_000
    db.commit()
    runner = AgentRunner(NotConfiguredProvider(), REGISTRY, get_settings())
    for name in ("Насте", "Овечкину"):
        events = run(runner, f"выплати зарплату {name}")
        payment = next(event["payment"] for event in events if event["type"] == "confirmation_required")
        request_code(client, payment, otp_sender)
        assert confirm(client, payment, otp_sender).status_code == 200
    before = balance(client)

    def draft_batch():
        events = run(runner, "переведи зарплату всем, кроме алишера")
        return next(event["payment"] for event in events if event["type"] == "confirmation_required")

    without_context = run(runner, "переведи всем кроме алишера")
    assert "Уточни" in without_context[-1]["text"]
    assert not any(event["type"] == "confirmation_required" for event in without_context)

    unpaid = run(runner, "кому надо платить зарплату")
    followup = run(runner, "оплати всем, кроме алишера", unpaid[-1]["conversation_id"])
    draft = next(event["payment"] for event in followup if event["type"] == "confirmation_required")
    overlapping = draft_batch()
    assert draft["amount"] == 3800
    assert {row["counterparty"]["name"] for row in draft["salary_items"]} == {
        "Алексей Белов", "Александр Пистолетов", "Иван Соколов",
    }
    assert balance(client) == before
    request_code(client, draft, otp_sender)
    signed = confirm(client, draft, otp_sender)
    assert signed.status_code == 200, signed.text
    assert len(signed.json()["receipt"]["transaction_ids"]) == 3
    assert balance(client) == before - 3800

    request_code(client, overlapping, otp_sender)
    assert confirm(client, overlapping, otp_sender).status_code == 409
    assert balance(client) == before - 3800
    remaining = run(runner, "кому еще надо платить зарплату")[-1]["text"]
    assert "Алишер Тагирович" in remaining and "Алексей Белов" not in remaining



@pytest.mark.parametrize("funded", [False, True])
def test_salary_batch_typo_opens_card_and_debits_only_on_confirmation(client, db, otp_sender, funded):
    import json

    from app.mock_bank.service import primary_account
    from app.services.payroll import salary_batch_command

    assert salary_batch_command("Перевели зарплату всем?") is None
    if funded:
        primary_account(db).balance_minor += 1_000_000
        db.commit()
    before = balance(client)
    response = client.post("/api/agent/chat", json={"message": "Перевели зарплату всем, кроме Анастасии"})
    assert response.status_code == 200
    events = [json.loads(line) for line in response.text.splitlines()]
    draft = next(event["payment"] for event in events if event["type"] == "confirmation_required")
    assert draft["status"] == "draft"
    assert draft["amount"] == 6650
    assert len(draft["salary_items"]) == 5
    assert all(item["counterparty"]["name"] != "Анастасия Синяк" for item in draft["salary_items"])
    assert "черновик" in events[-1]["text"]
    assert balance(client) == before

    if not funded:
        assert draft["risk"]["shortfall"] > 0
        blocked = client.post(f"/bank/payments/{draft['id']}/send-code")
        assert blocked.status_code == 409
        assert blocked.json()["error"]["code"] == "cash_gap"
        assert not otp_sender
        assert balance(client) == before
        return

    request_code(client, draft, otp_sender)
    assert balance(client) == before
    signed = confirm(client, draft, otp_sender)
    assert signed.status_code == 200, signed.text
    assert signed.json()["status"] == "executed"
    assert len(signed.json()["receipt"]["transaction_ids"]) == 5
    assert balance(client) == before - 6650
