"""Правило подтверждения: черновик не списывает деньги, списание — только OTP + токен UI."""
def balance(client):
    return client.get("/bank/account").json()["primary"]["balance"]


def romashka_id(client):
    return client.get("/bank/counterparties", params={"q": "ООО Ромашка"}).json()["matches"][0]["id"]


def create(client, amount="1200.00"):
    r = client.post("/bank/payments", json={"counterparty_id": romashka_id(client), "amount": amount,
                                            "purpose": "Оплата за услуги"})
    assert r.status_code == 201, r.text
    return r.json()


def request_code(client, payment, otp_sender):
    r = client.post(f"/bank/payments/{payment['id']}/send-code")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "awaiting_otp"
    assert body["channels"] == ["telegram"]
    assert "code" not in body and otp_sender["code"] not in str(body)
    return body


def confirm(client, payment, otp_sender):
    return client.post(f"/bank/payments/{payment['id']}/confirm",
                       json={"token": payment["confirm_token"], "otp": otp_sender["code"]})


def test_create_payment_is_draft_and_does_not_debit(client):
    before = balance(client)
    p = create(client)
    assert p["status"] == "draft"
    assert p["balance_after"] == round(before - 1200, 2)
    assert balance(client) == before


def test_confirm_requires_sent_code(client, otp_sender):
    before = balance(client)
    p = create(client)
    r = client.post(f"/bank/payments/{p['id']}/confirm",
                    json={"token": p["confirm_token"], "otp": "123456"})
    assert r.status_code == 409
    assert "код" in r.json()["error"]["message"].lower()
    assert balance(client) == before


def test_wrong_otp_does_not_debit_and_counts_attempts(client, otp_sender):
    before = balance(client)
    p = create(client)
    request_code(client, p, otp_sender)
    r = client.post(f"/bank/payments/{p['id']}/confirm",
                    json={"token": p["confirm_token"], "otp": "000000" if otp_sender["code"] != "000000" else "111111"})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "invalid_confirmation_token"
    assert balance(client) == before
    assert client.get(f"/bank/payments/{p['id']}").json()["status"] == "awaiting_otp"


def test_confirm_requires_valid_token(client, otp_sender):
    before = balance(client)
    p = create(client)
    request_code(client, p, otp_sender)
    r = client.post(f"/bank/payments/{p['id']}/confirm", json={"token": "wrong-token-123", "otp": otp_sender["code"]})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "invalid_confirmation_token"
    assert balance(client) == before


def test_confirm_debits_once_and_records_transaction(client, otp_sender):
    before = balance(client)
    p = create(client)
    request_code(client, p, otp_sender)
    r = confirm(client, p, otp_sender)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "executed"
    assert body["transaction_id"] is not None
    assert balance(client) == round(before - 1200, 2)
    tx = client.get(f"/bank/transactions/{body['transaction_id']}").json()
    assert tx["category"] == "expense" and tx["direction"] == "out"
    # повтор с тем же токеном и тем же кодом — отказ, повторного списания нет
    assert confirm(client, p, otp_sender).status_code == 409
    assert balance(client) == round(before - 1200, 2)


def test_executed_payment_keeps_its_balances_after_later_payments(client, otp_sender):
    before = balance(client)
    first = create(client)
    request_code(client, first, otp_sender)
    confirmed = confirm(client, first, otp_sender)
    assert confirmed.status_code == 200
    after = balance(client)
    assert confirmed.json()["balance_before"] == before
    assert confirmed.json()["balance_after"] == after

    later = create(client, "100.00")
    request_code(client, later, otp_sender)
    assert confirm(client, later, otp_sender).status_code == 200

    history = client.get(f"/bank/payments/{first['id']}").json()
    assert history["balance_before"] == before
    assert history["balance_after"] == after
    assert history["balance_now"] == balance(client) != after


def test_cancel_then_confirm_is_rejected(client, otp_sender):
    p = create(client)
    request_code(client, p, otp_sender)
    assert client.post(f"/bank/payments/{p['id']}/cancel").json()["status"] == "cancelled"
    assert confirm(client, p, otp_sender).status_code == 409


def test_insufficient_funds_on_create(client):
    r = client.post("/bank/payments", json={"counterparty_id": romashka_id(client), "amount": "999999.00",
                                            "purpose": "Слишком много"})
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["code"] == "insufficient_funds"
    assert err["details"]["shortfall"] > 0


def test_insufficient_funds_on_confirm(client, db, otp_sender):
    from app.mock_bank.service import primary_account

    payment = create(client, amount="100.00")
    request_code(client, payment, otp_sender)
    primary_account(db).balance_minor = 1000
    db.commit()

    rejected = confirm(client, payment, otp_sender)
    assert rejected.status_code == 409
    assert rejected.json()["error"]["code"] == "insufficient_funds"
    assert client.get(f"/bank/payments/{payment['id']}").json()["status"] == "failed"
    assert balance(client) == 10


def test_audit_records_payment_lifecycle(client, otp_sender):
    p = create(client)
    request_code(client, p, otp_sender)
    assert confirm(client, p, otp_sender).status_code == 200
    actions = [a["action"] for a in client.get("/api/audit").json()]
    assert "payment.draft_created" in actions and "payment.confirmed" in actions
    assert "payment.otp_sent" in actions and "payment.code_requested" in actions
