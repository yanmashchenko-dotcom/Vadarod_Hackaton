"""Общие DTO банковских данных. Деньги всегда в копейках (minor units)."""
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any


@dataclass(frozen=True)
class ClientInfo:
    id: int
    name: str
    unp: str
    kind: str = "ip"


@dataclass(frozen=True)
class AccountInfo:
    id: int
    client_id: int
    number: str
    title: str
    currency: str
    balance_minor: int
    is_primary: bool = False


@dataclass(frozen=True)
class ContractInfo:
    id: str
    client_id: int
    number: str
    title: str
    status: str
    date_from: date | None = None
    date_to: date | None = None
    details: dict[str, Any] | None = None


@dataclass(frozen=True)
class TransactionInfo:
    id: int
    account_id: int
    booked_at: datetime
    direction: str
    amount_minor: int
    counterparty_id: int | None = None
    counterparty_name: str = ""
    purpose: str = ""
    category: str | None = None
    needs_review: bool = False
    tax_period: str | None = None
    payment_id: int | None = None


@dataclass(frozen=True)
class CounterpartyInfo:
    id: int
    name: str
    unp: str = ""
    iban: str = ""
    bank_name: str = ""
    kind: str = "contractor"


@dataclass(frozen=True)
class DocumentInfo:
    id: str
    client_id: int
    doc_type: str
    number: str
    date: date | None
    status: str
    amount_minor: int | None = None
    counterparty_name: str = ""
    purpose: str = ""
    details: dict[str, Any] | None = None


@dataclass(frozen=True)
class InvoiceInfo:
    id: int
    client_id: int
    number: str
    date: date
    due_date: date | None
    amount_minor: int
    counterparty_name: str
    status: str = "open"
