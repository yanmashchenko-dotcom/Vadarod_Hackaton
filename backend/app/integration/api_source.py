"""HTTP-адаптер к банковскому API хакатона (JWT + X-Request-ID).

Использует те же DTO, что и демо-архив. В API-режиме локальная БД приложения
не хранит клиентов, счета и операции банка: ответы живут только в памяти
текущего запроса агента.
"""
import time
import uuid
from datetime import date
from typing import Any

import httpx

from ..config import Settings
from ..errors import DemoApiFailure, NotFound, Unauthorized, ValidationFailed
from .contract import BankDataProvider
from .mapping import money, to_dto
from .models import (AccountInfo, ClientInfo, ContractInfo, CounterpartyInfo,
                     DocumentInfo, InvoiceInfo, TransactionInfo)


class BankApiDataProvider:
    source = "api"

    def __init__(self, settings: Settings, client: httpx.Client | None = None):
        self.settings = settings
        self.base_url = settings.bank_api_base_url.rstrip("/")
        self.token = settings.bank_api_token
        self.timeout = settings.bank_api_timeout_seconds
        self.retries = settings.bank_api_retries
        self.client = client

    def _request(self, path: str, *, params: dict[str, Any] | None = None) -> Any:
        url = f"{self.base_url}{path}"
        headers = {"X-Request-ID": str(uuid.uuid4())}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        request_id = headers["X-Request-ID"]

        response: httpx.Response | None = None
        last_error: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                if self.client is not None:
                    response = self.client.get(url, params=params, headers=headers)
                else:
                    with httpx.Client(timeout=self.timeout) as client:
                        response = client.get(url, params=params, headers=headers)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc
                if attempt < self.retries:
                    time.sleep(0.2 * (attempt + 1))
                    continue
                raise DemoApiFailure(f"Банковский API недоступен: {type(exc).__name__}",
                                     request_id=request_id) from exc
            if response.status_code >= 500 and attempt < self.retries:
                time.sleep(0.2 * (attempt + 1))
                continue
            break
        if response is None:
            raise DemoApiFailure("Банковский API не ответил", request_id=request_id) from last_error

        if response.status_code == 401:
            raise Unauthorized("Токен банковского API недействителен", request_id=request_id)
        if response.status_code == 403:
            raise Unauthorized("Нет прав на данные этого клиента", request_id=request_id)
        if response.status_code == 404:
            raise NotFound(f"Объект не найден в банке: {path}", request_id=request_id)
        if response.status_code >= 500:
            raise DemoApiFailure(f"Банковский API вернул ошибку {response.status_code}",
                                 request_id=request_id)
        if response.status_code >= 400:
            raise ValidationFailed(f"Некорректный запрос к банку ({response.status_code})",
                                   request_id=request_id)
        try:
            return response.json()
        except ValueError as exc:
            raise DemoApiFailure("Банковский API вернул некорректный JSON",
                                 request_id=request_id) from exc

    def get_client(self, client_id: int) -> ClientInfo:
        raw = self._request(f"/api/v1/clients/{client_id}")
        opf = raw.get("type") or {}
        return ClientInfo(
            id=int(raw.get("Id", raw.get("id", client_id))),
            name=raw.get("name", ""),
            unp=raw.get("unp", ""),
            kind="ip" if str(opf.get("nameShort", "")).lower() in {"ип", "ip"} else "ul",
        )

    def _client_accounts(self, client_id: int) -> list[str]:
        raw = self._request(f"/api/v1/clients/{client_id}")
        return list(raw.get("accounts", []))

    def list_accounts(self, client_id: int) -> list[AccountInfo]:
        numbers = self._client_accounts(client_id)
        result = []
        for index, number in enumerate(numbers):
            info = self.get_account_info(number)
            result.append(AccountInfo(info.id or index + 1, client_id, info.number, info.title,
                                      info.currency, info.balance_minor, index == 0))
        return result

    def get_account_info(self, account_id: str) -> AccountInfo:
        raw = self._request(f"/api/v1/accounts/{account_id}/balance")
        currency = raw.get("currency") or {}
        return AccountInfo(
            id=0,
            client_id=int(raw.get("clientId", 0)),
            number=raw.get("accountNumber", account_id),
            title="Расчётный счёт",
            currency=currency.get("alphaCode") or currency.get("code") or "BYN",
            balance_minor=money(raw.get("balance"), "balance"),
            is_primary=True,
        )

    def get_contract_details(self, contract_id: str) -> ContractInfo:
        return to_dto(ContractInfo, self._request(f"/api/v1/contracts/{contract_id}"))

    def list_contracts(self, client_id: int) -> list[ContractInfo]:
        return [to_dto(ContractInfo, item)
                for item in self._request(f"/api/v1/clients/{client_id}/contracts")]

    def list_transactions(self, account_id: str, *, date_from: date | None = None,
                          date_to: date | None = None, limit: int = 50) -> list[TransactionInfo]:
        params: dict[str, Any] = {"limit": limit}
        if date_from:
            params["dateFrom"] = date_from.isoformat()
        if date_to:
            params["dateTo"] = date_to.isoformat()
        return [to_dto(TransactionInfo, item)
                for item in self._request(f"/api/v1/accounts/{account_id}/transactions", params=params)]

    def list_counterparties(self, client_id: int) -> list[CounterpartyInfo]:
        raw = self._request(f"/api/v1/clients/{client_id}/counterparties")
        result = []
        for index, item in enumerate(raw, 1):
            row = dict(item)
            identifier = row.get("counterparty_id") or row.get("id") or index
            if isinstance(identifier, str):
                # Спецификация банка отдаёт коды вида CP-009; DTO — числовой id.
                suffix = identifier.rsplit("-", 1)[-1]
                identifier = int(suffix) if suffix.isdigit() else index
            row["id"] = identifier
            row["iban"] = row.get("account", row.get("iban", ""))
            row["bank_name"] = row.get("bankName", row.get("bank", row.get("bank_name", "")))
            result.append(to_dto(CounterpartyInfo, row))
        return result

    def list_documents(self, client_id: int, *, doc_type: str | None = None) -> list[DocumentInfo]:
        params = {"docType": doc_type} if doc_type else None
        raw = self._request(f"/api/v1/clients/{client_id}/documents", params=params)
        result = []
        for item in raw:
            raw_attrs = item.get("attributes", [])
            if isinstance(raw_attrs, dict):
                attrs = raw_attrs
            else:
                attrs = {a["enumName"]: a.get("value") for a in raw_attrs if isinstance(a, dict)}
            status = item.get("status")
            status_name = status.get("name", "") if isinstance(status, dict) else str(status or "")
            row = dict(item)
            row["number"] = attrs.get("DOC_NUMBER", attrs.get("COMMON_COLUMNS_DOC_NUMBER", item.get("number", "")))
            row["amount"] = attrs.get("COMMON_COLUMNS_AMOUNT")
            row["purpose"] = attrs.get("PAYMENT_PURPOSE", "")
            row["counterparty_name"] = attrs.get("COMMON_COLUMNS_CONTRAGENT", "")
            row["status"] = status_name
            row["date"] = attrs.get("COMMON_COLUMNS_DOC_DATE") or item.get("created_at")
            row["details"] = attrs
            result.append(to_dto(DocumentInfo, row))
        return result

    def list_invoices(self, client_id: int) -> list[InvoiceInfo]:
        return [to_dto(InvoiceInfo, item)
                for item in self._request(f"/api/v1/clients/{client_id}/invoices")]

    def wait_for_document(self, document_id: str, *, timeout: float = 30,
                          interval: float = 1) -> DocumentInfo:
        deadline = time.monotonic() + timeout
        while True:
            raw = self._request(f"/api/v1/documents/{document_id}")
            if (raw.get("status") or {}).get("name") not in {"В обработке", "Черновик", "Принят банком"}:
                return to_dto(DocumentInfo, raw)
            if time.monotonic() >= deadline:
                raise ValidationFailed("Банк не подтвердил статус документа вовремя",
                                       document_id=document_id)
            time.sleep(interval)
