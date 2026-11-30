"""Правило подтверждения: создание не списывает деньги, списание — только с токеном."""


def balance(client):
    return client.get("/bank/account").json()["primary"]["balance"]


def romashka_id(client):
    return client.get("/bank/counterparties", params={"q": "ООО Ромашка"}).json()["matches"][0]["id"]


def create(client, amount="1200.00"):
    r = client.post("/bank/payments", json={"counterparty_id": romashka_id(client), "amount": amount,
                                            "purpose": "Оплата за услуги"})
    assert r.status_code == 201, r.text
    return r.json()


def test_create_payment_is_pending_and_does_not_debit(client):
    before = balance(client)
    p = create(client)
    assert p["status"] == "pending_confirmation"
    assert p["balance_after"] == round(before - 1200, 2)
    assert balance(client) == before


def test_confirm_requires_valid_token(client):
    before = balance(client)
    p = create(client)
    r = client.post(f"/bank/payments/{p['id']}/confirm", json={"token": "wrong-token-123"})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "invalid_confirmation_token"
    assert balance(client) == before
    assert client.get(f"/bank/payments/{p['id']}").json()["status"] == "pending_confirmation"


def test_confirm_debits_once_and_records_transaction(client):
    before = balance(client)
    p = create(client)
    r = client.post(f"/bank/payments/{p['id']}/confirm", json={"token": p["confirm_token"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "executed"
    assert body["transaction_id"] is not None
    assert balance(client) == round(before - 1200, 2)
    tx = client.get(f"/bank/transactions/{body['transaction_id']}").json()
    assert tx["category"] == "expense" and tx["direction"] == "out"
    # повтор с тем же токеном — отказ, повторного списания нет
    again = client.post(f"/bank/payments/{p['id']}/confirm", json={"token": p["confirm_token"]})
    assert again.status_code == 409
    assert balance(client) == round(before - 1200, 2)


def test_cancel_then_confirm_is_rejected(client):
    p = create(client)
    assert client.post(f"/bank/payments/{p['id']}/cancel").json()["status"] == "cancelled"
    r = client.post(f"/bank/payments/{p['id']}/confirm", json={"token": p["confirm_token"]})
    assert r.status_code == 409


def test_insufficient_funds_on_create(client):
    r = client.post("/bank/payments", json={"counterparty_id": romashka_id(client), "amount": "999999.00",
                                            "purpose": "Слишком много"})
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["code"] == "insufficient_funds"
    assert err["details"]["shortfall"] > 0


def test_insufficient_funds_on_confirm(client):
    bal = balance(client)
    p1 = create(client, amount=f"{bal - 10:.2f}")
    p2 = create(client, amount="100.00")
    assert client.post(f"/bank/payments/{p1['id']}/confirm", json={"token": p1["confirm_token"]}).status_code == 200
    r = client.post(f"/bank/payments/{p2['id']}/confirm", json={"token": p2["confirm_token"]})
    assert r.status_code == 409
    assert client.get(f"/bank/payments/{p2['id']}").json()["status"] == "failed"


def test_audit_records_payment_lifecycle(client):
    p = create(client)
    client.post(f"/bank/payments/{p['id']}/confirm", json={"token": p["confirm_token"]})
    actions = [a["action"] for a in client.get("/api/audit").json()]
    assert "payment.created" in actions and "payment.confirmed" in actions
