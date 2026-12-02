"""Прогноз: facts и assumptions разделены, демо-ошибка API объяснима."""
import pytest

from app.services import notify
from app.config import get_settings


def test_forecast_separates_facts_and_assumptions(client):
    r = client.get("/bank/forecast", params={"horizon_days": 30})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["horizon_days"] == 30
    assert body["balance"] > 0
    assert body["facts"] and body["assumptions"]
    assert "Остаток на счёте" in " ".join(body["facts"])
    assert "допущени" in " ".join(body["assumptions"]).lower()
    assert body["formula"]
    assert body["tax_due"] >= 0
    for row in body["planned_outflows"]:
        assert row["kind"] in {"fact", "assumption"}


def test_demo_api_failure_is_retryable_error(client):
    r = client.get("/bank/demo/fail")
    assert r.status_code == 500
    body = r.json()["error"]
    assert body["code"] == "bank_api_unavailable"
    assert "Попробуйте" in body["message"]


def test_not_configured_channels_report_plain_error(monkeypatch):
    s = get_settings()
    s.telegram_bot_token = ""
    s.telegram_chat_id = ""
    s.smtp_host = ""
    s.smtp_user = ""
    s.smtp_password = ""
    s.owner_email = ""
    assert s.configured_otp_channels == []
    with pytest.raises(notify.NotifyNotConfigured) as e:
        notify.send_code(s, "123456", 1)
    assert "Не настроен канал" in e.value.message


def test_calendar_rolls_recurring_payments_forward_and_keeps_invoices(client):
    short = client.get("/bank/forecast", params={"horizon_days": 30}).json()
    long = client.get("/bank/forecast", params={"horizon_days": 60}).json()
    assert [row["date"] for row in long["planned_outflows"]] == sorted(
        row["date"] for row in long["planned_outflows"]
    )
    invoices = [row for row in long["planned_outflows"] if row["source"] == "invoice"]
    assert len(invoices) == 3 and sum(row["amount"] for row in invoices) == 2150
    assert all(row["date"] == long["as_of"] for row in invoices)
    assert len([row for row in short["planned_outflows"] if row["title"] == "Аренда офиса"]) == 1
    assert len([row for row in long["planned_outflows"] if row["title"] == "Аренда офиса"]) == 2
    assert [item["date"] for item in long["expected_inflows"]] == ["2026-12-31", "2027-01-31"]
