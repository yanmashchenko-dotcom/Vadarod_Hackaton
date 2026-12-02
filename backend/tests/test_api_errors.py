def test_unknown_counterparty_404(client):
    r = client.post("/bank/payments", json={"counterparty_id": 9999, "amount": "10.00", "purpose": "Тест"})
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"


def test_non_positive_amount_422(client):
    r = client.post("/bank/payments", json={"counterparty_id": 1, "amount": "-5", "purpose": "Тест"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_failed"


def test_unknown_payment_404(client):
    assert client.post("/bank/payments/777/confirm",
                       json={"token": "whatever-123", "otp": "123456"}).status_code == 404


def test_bad_period_422(client):
    r = client.get("/bank/taxes/summary", params={"period": "ноябрь"})
    assert r.status_code == 422


def test_counterparty_not_found(client):
    body = client.get("/bank/counterparties", params={"q": "Зеленоглазое такси"}).json()
    assert body["matches"] == [] and "не найден" in body["note"]


def test_similar_counterparties_are_flagged(client):
    body = client.get("/bank/counterparties", params={"q": "Ромашка"}).json()
    assert body["exact"] is True
    assert "Ромашка-Плюс" in body["note"]


def test_manual_category_change_with_rule_reclassifies(client):
    review = client.get("/bank/transactions", params={"needs_review": True, "limit": 50}).json()["items"]
    assert len(review) >= 2
    tx = next(t for t in review if t["counterparty_name"] == "Петров И.В.")
    r = client.patch(f"/bank/transactions/{tx['id']}/category",
                     json={"category": "revenue", "remember": True, "remember_by": "keyword",
                           "keyword": "по номеру телефона"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["transaction"]["category"] == "revenue"
    assert body["transaction"]["category_source"] == "user"
    assert body["rule_created"] is True


def test_seed_shape(client):
    page = client.get("/bank/transactions", params={"limit": 200}).json()
    assert page["total"] >= 40
    # 8 дополнительных контрагентов для классификации + 15 из материалов хакатона
    assert len(client.get("/bank/counterparties").json()) == 23
