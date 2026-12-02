"""Spec API из папки Хакатон: баланс, клиент, контрагенты, документы, подпись OTP."""
import pytest

H = {"Authorization": "Bearer demo"}
CID = 2000000020
ACCOUNT = "BY02BPSB30121962750139330010"


def test_balance_client_and_counterparties(client):
    r = client.get(f"/api/v1/accounts/{ACCOUNT}/balance", headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["balance"] == "24950.00" and r.json()["clientId"] == CID

    c = client.get(f"/api/v1/clients/{CID}", headers=H).json()
    assert c["unp"] == "791006979" and "Васин" in c["name"]

    cps = client.get(f"/api/v1/clients/{CID}/counterparties", headers=H).json()
    assert len(cps) == 3 and all(c["counterparty_id"].startswith("CP-") for c in cps)

    empty = client.get(f"/api/v1/clients/{CID}/counterparties", params={"name": "Нет такого"}, headers=H).json()
    assert empty == []


def test_request_id_is_echoed(client):
    r = client.get("/api/meta", headers={"X-Request-ID": "demo-req-123"})
    assert r.headers["X-Request-ID"] == "demo-req-123"


def test_auth_and_missing_account(client):
    assert client.get(f"/api/v1/accounts/{ACCOUNT}/balance").status_code == 401
    assert client.get("/api/v1/accounts/BY00UNKNOWN/balance", headers=H).status_code == 404


def test_document_history_and_statuses(client):
    docs = client.get(f"/api/v1/clients/{CID}/documents", headers=H).json()
    assert len(docs) == 6
    assert all(d["status"] == "Исполнен" for d in docs)
    assert docs[0]["attributes"]["COMMON_COLUMNS_CONTRAGENT"] == "ООО Альфа"


def test_document_lifecycle_draft_fill_sign_otp(client, otp_sender):
    created = client.post(f"/api/v1/clients/{CID}/documents", headers={**H, "X-Idempotency-Key": "create-0001"},
                          json={"docType": "PAYDOCBY", "attributes": {"COMMON_COLUMNS_CONTRAGENT": "ООО Альфа"}})
    assert created.status_code == 201, created.text
    doc = created.json()
    assert doc["status"] == "Черновик" and doc["docType"] == "PAYDOCBY"

    # повтор того же ключа не создаёт второй черновик
    assert client.post(f"/api/v1/clients/{CID}/documents", headers={**H, "X-Idempotency-Key": "create-0001"},
                       json={"attributes": {}}).status_code == 409

    filled = client.patch(f"/api/v1/clients/{CID}/documents/{doc['id']}",
                          headers={**H, "X-Idempotency-Key": "fill-00001"},
                          json={"attributes": {"COMMON_COLUMNS_AMOUNT": "1250.00",
                                               "PAYMENT_PURPOSE": "Оплата по договору № 12",
                                               "COMMON_COLUMNS_CUSTOMER_ACCOUNT": ACCOUNT}})
    assert filled.status_code == 200, filled.text
    assert filled.json()["payment_id"] is not None

    before = client.get(f"/api/v1/accounts/{ACCOUNT}/balance", headers=H).json()["balance"]
    sent = client.post(f"/api/v1/clients/{CID}/documents/{doc['id']}/send-code", headers=H)
    assert sent.status_code == 200, sent.text
    assert otp_sender["code"] not in sent.text
    assert set(sent.json()["channels"]) <= {"telegram", "email"}

    signed = client.post(f"/api/v1/clients/{CID}/documents/{doc['id']}/sign",
                         headers={**H, "X-Idempotency-Key": "sign-00001"},
                         json={"signType": "OTP_SMS", "signature": otp_sender["code"]})
    assert signed.status_code == 200, signed.text
    assert signed.json()["status"] == "Исполнен"
    after = client.get(f"/api/v1/accounts/{ACCOUNT}/balance", headers=H).json()["balance"]
    assert float(before) - float(after) == 1250.0

    # без OTP подписать нельзя
    doc2 = client.post(f"/api/v1/clients/{CID}/documents", headers={**H, "X-Idempotency-Key": "create-0002"},
                       json={"attributes": {}}).json()
    client.patch(f"/api/v1/clients/{CID}/documents/{doc2['id']}",
                 headers={**H, "X-Idempotency-Key": "fill-00002"},
                 json={"attributes": {"COMMON_COLUMNS_AMOUNT": "10.00", "PAYMENT_PURPOSE": "Тест",
                                      "COMMON_COLUMNS_CONTRAGENT": "ООО Альфа"}})
    assert client.post(f"/api/v1/clients/{CID}/documents/{doc2['id']}/sign",
                       headers={**H, "X-Idempotency-Key": "sign-00002"},
                       json={"signature": "123456"}).status_code == 409


def test_spec_errors_and_no_otp_code_in_audit(client, otp_sender):
    assert client.post(f"/api/v1/clients/{CID}/documents", headers=H, json={"attributes": {}}).status_code == 422
    doc = client.post(f"/api/v1/clients/{CID}/documents", headers={**H, "X-Idempotency-Key": "create-0003"},
                      json={"attributes": {}}).json()
    bad = client.patch(f"/api/v1/clients/{CID}/documents/{doc['id']}",
                       headers={**H, "X-Idempotency-Key": "fill-00003"},
                       json={"attributes": {"COMMON_COLUMNS_AMOUNT": "10.00", "PAYMENT_PURPOSE": "Тест",
                                            "COMMON_COLUMNS_CONTRAGENT": "Неизвестный ООО"}})
    assert bad.status_code == 422
    assert client.get(f"/api/v1/clients/999/documents/{doc['id']}", headers=H).status_code == 404

    client.patch(f"/api/v1/clients/{CID}/documents/{doc['id']}",
                 headers={**H, "X-Idempotency-Key": "fill-00004"},
                 json={"attributes": {"COMMON_COLUMNS_AMOUNT": "10.00", "PAYMENT_PURPOSE": "Тест",
                                      "COMMON_COLUMNS_CONTRAGENT": "ООО Альфа"}})
    client.post(f"/api/v1/clients/{CID}/documents/{doc['id']}/send-code", headers=H)
    audit = client.get("/api/audit").text
    assert otp_sender["code"] not in audit
