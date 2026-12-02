"""Демо-провайдер: читает синтетические банковские данные из ZIP-архива."""
import json
from datetime import date
from pathlib import Path
from zipfile import ZipFile

from ..errors import NotFound
from .contract import BankDataProvider
from .mapping import to_dto
from .models import (AccountInfo, ClientInfo, ContractInfo, CounterpartyInfo,
                     DocumentInfo, InvoiceInfo, TransactionInfo)

FILES = {
    "clients": ClientInfo, "accounts": AccountInfo, "contracts": ContractInfo,
    "transactions": TransactionInfo, "counterparties": CounterpartyInfo,
    "documents": DocumentInfo, "invoices": InvoiceInfo,
}


class ZipDataProvider:
    """Офлайн-источник для хакатона. Данные синтетические, кэш в памяти допустим."""

    source = "zip"

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._cache: dict[str, list] | None = None

    def _load(self) -> dict[str, list]:
        if self._cache is not None:
            return self._cache
        if not self.path.exists():
            raise NotFound(f"Демо-архив банка не найден: {self.path}")
        data: dict[str, list] = {}
        with ZipFile(self.path) as archive:
            for name, dto_type in FILES.items():
                filename = f"{name}.json"
                if filename not in archive.namelist():
                    data[name] = []
                    continue
                rows = json.loads(archive.read(filename))
                if not isinstance(rows, list):
                    raise ValueError(f"Ожидался массив в {filename}")
                if name == "invoices":
                    rows = [{
                        "id": row["id"], "client_id": row.get("client_id", 2000000020),
                        "number": row["number"], "date": str(row.get("received_at", ""))[:10],
                        "due_date": row.get("due_date"), "amount_minor": row["amount_minor"],
                        "counterparty_name": row.get("counterparty_name", ""),
                        "status": row.get("status", "open"),
                    } for row in rows]
                data[name] = [to_dto(dto_type, row) for row in rows]
        self._cache = data
        return data

    def get_client(self, client_id: int) -> ClientInfo:
        for item in self._load()["clients"]:
            if item.id == client_id:
                return item
        raise NotFound(f"Клиент #{client_id} не найден", client_id=client_id)

    def list_accounts(self, client_id: int) -> list[AccountInfo]:
        return [a for a in self._load()["accounts"] if a.client_id == client_id]

    def get_account_info(self, account_id: str) -> AccountInfo:
        for item in self._load()["accounts"]:
            if item.number == account_id:
                return item
        raise NotFound(f"Счёт {account_id} не найден", account_id=account_id)

    def get_contract_details(self, contract_id: str) -> ContractInfo:
        for item in self._load()["contracts"]:
            if item.id == contract_id:
                return item
        raise NotFound(f"Договор {contract_id} не найден", contract_id=contract_id)

    def list_contracts(self, client_id: int) -> list[ContractInfo]:
        return [c for c in self._load()["contracts"] if c.client_id == client_id]

    def list_transactions(self, account_id: str, *, date_from: date | None = None,
                          date_to: date | None = None, limit: int = 50) -> list[TransactionInfo]:
        account = self.get_account_info(account_id)
        items = [t for t in self._load()["transactions"] if t.account_id == account.id]
        if date_from:
            items = [t for t in items if t.booked_at.date() >= date_from]
        if date_to:
            items = [t for t in items if t.booked_at.date() <= date_to]
        return sorted(items, key=lambda t: t.booked_at, reverse=True)[:limit]

    def list_counterparties(self, client_id: int) -> list[CounterpartyInfo]:
        return list(self._load()["counterparties"])

    def list_documents(self, client_id: int, *, doc_type: str | None = None) -> list[DocumentInfo]:
        items = [d for d in self._load()["documents"] if d.client_id == client_id]
        if doc_type:
            items = [d for d in items if d.doc_type == doc_type]
        return items

    def list_invoices(self, client_id: int) -> list[InvoiceInfo]:
        return [i for i in self._load()["invoices"] if i.client_id == client_id]
