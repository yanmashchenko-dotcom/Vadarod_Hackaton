"""Контракт источника банковских данных: ZIP, API-маппинг, переключение режима."""
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from app.config import Settings
from app.integration.api_source import BankApiDataProvider
from app.integration.models import (AccountInfo, ClientInfo, CounterpartyInfo,
                                    DocumentInfo, TransactionInfo)
from app.integration.zip_source import ZipDataProvider
from app.models import Account
from app.tools.bank_tools import (CreatePaymentParams, FindCounterpartyParams, create_payment,
                                  find_counterparty, get_balance)
from app.tools.registry import ToolContext


def test_zip_provider_returns_bank_dto():
    provider = ZipDataProvider(Path(__file__).resolve().parents[1] / "data" / "bank_demo.zip")
    client = provider.get_client(2000000020)
    assert "Васин" in client.name and client.unp == "791006979"

    accounts = provider.list_accounts(2000000020)
    assert accounts and accounts[0].balance_minor == 2_495_000

    info = provider.get_account_info("BY02BPSB30121962750139330010")
    assert info.currency == "BYN" and info.balance_minor == 2_495_000

    assert len(provider.list_counterparties(2000000020)) >= 3
    assert len(provider.list_documents(2000000020)) == 6
    assert provider.list_transactions("BY02BPSB30121962750139330010")


def test_api_provider_maps_balance_and_sends_headers():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("Authorization")
        seen["request_id"] = request.headers.get("X-Request-ID")
        return httpx.Response(200, json={
            "accountNumber": "BY02BPSB30121962750139330010",
            "clientId": 2000000020,
            "currency": {"code": "933", "alphaCode": "BYN"},
            "balance": "15420.50",
        })

    settings = Settings(bank_api_base_url="https://bank.example", bank_api_token="demo-token")
    provider = BankApiDataProvider(settings, client=httpx.Client(transport=httpx.MockTransport(handler)))
    info = provider.get_account_info("BY02BPSB30121962750139330010")

    assert info.balance_minor == 1_542_050 and info.currency == "BYN"
    assert seen["auth"] == "Bearer demo-token"
    assert seen["request_id"]


class FakeProvider:
    source = "api"

    def __init__(self):
        self.calls = []

    def list_accounts(self, client_id):
        self.calls.append(("accounts", client_id))
        return [AccountInfo(1, client_id, "BY00TEST", "Основной", "BYN", 777_00, True)]

    def get_client(self, client_id):
        return ClientInfo(client_id, "ИП Тест", "123456789")

    def list_counterparties(self, client_id):
        return [CounterpartyInfo(1, "ООО Тест", "200000101", "BY00CP", "Банк")]

    def list_transactions(self, account_id, *, date_from=None, date_to=None, limit=50):
        return [TransactionInfo(1, 1, datetime(2026, 12, 1, 10), "in", 100_00,
                                counterparty_name="ООО Тест", purpose="Тест")]

    def list_documents(self, client_id, *, doc_type=None):
        return [DocumentInfo("1", client_id, "PAYDOCBY", "1", date(2026, 12, 1), "Исполнен")]

    def list_invoices(self, client_id):
        return []


def test_external_mode_reads_balance_from_provider(db):
    provider = FakeProvider()
    settings = Settings(data_source="api")
    ctx = ToolContext(db=db, settings=settings, conversation_id="unit", bank=provider)
    out = get_balance(ctx, None)
    assert out.data["primary_account"]["balance"] == 777.0
    assert out.data["source"] == "bank_api"
    assert provider.calls == [("accounts", settings.owner_client_id)]


def test_external_mode_finds_counterparty_from_provider(db):
    provider = FakeProvider()
    settings = Settings(data_source="api")
    ctx = ToolContext(db=db, settings=settings, conversation_id="unit", bank=provider)
    out = find_counterparty(ctx, FindCounterpartyParams(query="Тест"))
    assert out.data["source"] == "bank_api"
    assert out.data["matches"][0]["name"] == "ООО Тест"
    assert out.data["matches"][0]["id"] > 0


def test_external_mode_creates_payment_context_on_demand(db):
    provider = FakeProvider()
    settings = Settings(data_source="api")
    ctx = ToolContext(db=db, settings=settings, conversation_id="unit", bank=provider)
    found = find_counterparty(ctx, FindCounterpartyParams(query="Тест"))
    draft = create_payment(ctx, CreatePaymentParams(
        counterparty_id=found.data["matches"][0]["id"], amount=Decimal("100.00"),
        purpose="Оплата по счёту за услуги",
    ))
    assert draft.data["amount"] == 100.0
    assert db.scalar(select(Account).where(Account.number == "BY00TEST")) is not None


def test_api_provider_errors_are_domain_errors():
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "unauthorized"})

    settings = Settings(bank_api_base_url="https://bank.example")
    provider = BankApiDataProvider(settings, client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(Exception) as exc:
        provider.get_account_info("BY00TEST")
    assert exc.value.status_code == 401



def test_same_origin_serves_chat_and_keeps_api_routes(db, tmp_path):
    from fastapi.testclient import TestClient

    from app.main import create_app

    (tmp_path / "index.html").write_text("<html>RISK demo</html>")
    with TestClient(create_app(tmp_path)) as client:
        headers = {"Accept": "text/html"}
        for path in ("/", "/chat", "/profile"):
            assert client.get(path, headers=headers).text == "<html>RISK demo</html>"
        assert client.get("/api/health").json()["status"] == "ok"
        assert client.get("/bank/account").json()["primary"]["balance"] == 24950
        for path in ("/api/missing", "/bank/missing", "/missing.js"):
            assert client.get(path, headers=headers).status_code == 404


def test_seed_keeps_existing_balance(db, monkeypatch):
    from app import seed

    account = db.scalar(select(Account).where(Account.is_primary.is_(True)))
    account.balance_minor -= 12300
    expected = account.balance_minor
    db.commit()

    def unexpected_archive_read():
        pytest.fail("Existing database should not reimport the archive")

    monkeypatch.setattr(seed, "_read_archive", unexpected_archive_read)
    seed.seed(db)
    db.refresh(account)
    assert account.balance_minor == expected


def test_http_adapter_reads_the_demo_bank_routes(client):
    def forward(request: httpx.Request) -> httpx.Response:
        bank_response = client.get(request.url.raw_path.decode("ascii"), headers=request.headers)
        return httpx.Response(bank_response.status_code, content=bank_response.content)

    settings = Settings(bank_api_base_url="https://bank.example", bank_api_token="demo")
    with httpx.Client(transport=httpx.MockTransport(forward)) as http:
        provider = BankApiDataProvider(settings, client=http)
        accounts = provider.list_accounts(2000000020)
        assert accounts[0].balance_minor == 2_495_000
        assert provider.list_transactions(accounts[0].number)
        assert provider.list_documents(2000000020)
