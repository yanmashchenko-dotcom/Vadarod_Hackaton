"""Контракт источника банковских данных."""
from datetime import date
from typing import Protocol

from .models import (AccountInfo, ClientInfo, ContractInfo, CounterpartyInfo,
                     DocumentInfo, InvoiceInfo, TransactionInfo)


class BankDataProvider(Protocol):
    """Единый интерфейс для демо-архива, REST API и шины банка.

    Бизнес-логика работает только с этим контрактом и не знает, откуда данные:
    из ZIP-архива, HTTP API или другого коннектора. Реализации возвращают
    одинаковые DTO; деньги — в копейках, даты — date/datetime.
    """

    def get_client(self, client_id: int) -> ClientInfo: ...

    def list_accounts(self, client_id: int) -> list[AccountInfo]: ...

    def get_account_info(self, account_id: str) -> AccountInfo: ...

    def get_contract_details(self, contract_id: str) -> ContractInfo: ...

    def list_contracts(self, client_id: int) -> list[ContractInfo]: ...

    def list_transactions(self, account_id: str, *, date_from: date | None = None,
                          date_to: date | None = None, limit: int = 50) -> list[TransactionInfo]: ...

    def list_counterparties(self, client_id: int) -> list[CounterpartyInfo]: ...

    def list_documents(self, client_id: int, *, doc_type: str | None = None) -> list[DocumentInfo]: ...

    def list_invoices(self, client_id: int) -> list[InvoiceInfo]: ...
