"""Преобразование «сырых» данных банка в общие DTO."""
from dataclasses import MISSING, fields
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Callable

from ..errors import ValidationFailed
from ..services.money import to_minor
from .models import AccountInfo, ClientInfo, ContractInfo, CounterpartyInfo, DocumentInfo, InvoiceInfo, TransactionInfo


class MappingError(ValidationFailed):
    code = "bank_mapping_error"


def money(value: Any, field: str = "amount") -> int:
    """Decimal-строка, число или уже копейки — всё приводит к int minor units."""
    if isinstance(value, bool):
        raise MappingError(f"Некорректная сумма в поле {field}")
    try:
        return to_minor(Decimal(str(value).replace(" ", "").replace(",", ".")))
    except (InvalidOperation, ValueError) as exc:
        raise MappingError(f"Не удалось разобрать сумму в поле {field}: {value!r}") from exc


def as_date(value: Any, field: str = "date") -> date | None:
    if value in (None, ""):
        return None
    text = str(value)[:10]
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise MappingError(f"Не удалось разобрать дату в поле {field}: {value!r}")


def as_datetime(value: Any, field: str = "booked_at") -> datetime:
    if isinstance(value, datetime):
        return value
    if value in (None, ""):
        raise MappingError(f"Обязательное поле {field} отсутствует")
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise MappingError(f"Не удалось разобрать дату/время в поле {field}: {value!r}") from exc


def pick(row: dict[str, Any], *aliases: str, required: bool = False, default: Any = None) -> Any:
    for alias in aliases:
        if alias in row and row[alias] is not None:
            return row[alias]
    if required:
        raise MappingError(f"Отсутствует обязательное поле {aliases[0]}")
    return default


def pick_key(row: dict[str, Any], *aliases: str) -> tuple[str, Any]:
    for alias in aliases:
        if alias in row and row[alias] is not None:
            return alias, row[alias]
    return (aliases[0], None) if aliases else ("", None)


_FIELDS = {
    ClientInfo: ("id", "name", "unp", "kind"),
    AccountInfo: ("id", "client_id", "number", "title", "currency", "balance_minor", "is_primary"),
    ContractInfo: ("id", "client_id", "number", "title", "status", "date_from", "date_to", "details"),
    TransactionInfo: ("id", "account_id", "booked_at", "direction", "amount_minor", "counterparty_id",
                      "counterparty_name", "purpose", "category", "needs_review", "tax_period", "payment_id"),
    CounterpartyInfo: ("id", "name", "unp", "iban", "bank_name", "kind"),
    DocumentInfo: ("id", "client_id", "doc_type", "number", "date", "status", "amount_minor",
                   "counterparty_name", "purpose", "details"),
    InvoiceInfo: ("id", "client_id", "number", "date", "due_date", "amount_minor",
                  "counterparty_name", "status"),
}

ALIASES = {
    "client_id": ("client_id", "clientId", "idClient"),
    "account_id": ("account_id", "accountId", "Acct"),
    "number": ("number", "accountNumber", "Acct", "num", "contractNumber"),
    "title": ("title", "name", "Nm", "description"),
    "currency": ("currency", "Ccy", "ccy", "currencyCode"),
    "balance_minor": ("balance_minor", "balanceMinor", "balance", "Bal", "amount", "availableBalance"),
    "name": ("name", "fullName", "full_name", "Nm", "counterpartyName"),
    "unp": ("unp", "UNP", "TaxId", "taxId", "inn"),
    "iban": ("iban", "IBAN", "accountNumber", "Acct"),
    "booked_at": ("booked_at", "bookedAt", "date", "postingDate", "valueDate"),
    "direction": ("direction", "debitCredit", "operationType"),
    "amount_minor": ("amount_minor", "amountMinor", "amount", "Amount", "sum"),
    "counterparty_id": ("counterparty_id", "counterpartyId", "counterparty"),
    "counterparty_name": ("counterparty_name", "counterpartyName", "counterparty"),
    "purpose": ("purpose", "description", "narrative", "Purpose"),
    "id": ("id", "ID", "docId", "documentId", "contractId", "invoiceId"),
    "doc_type": ("doc_type", "docType", "documentType"),
    "status": ("status", "state", "docStatus"),
    "date": ("date", "docDate", "documentDate", "issueDate", "created_at"),
    "due_date": ("due_date", "dueDate", "payDueDate"),
    "date_from": ("date_from", "dateFrom", "startDate"),
    "date_to": ("date_to", "dateTo", "endDate"),
    "needs_review": ("needs_review", "needsReview"),
    "requires_review": ("needs_review", "needsReview"),
    "kind": ("kind", "type", "clientType"),
    "is_primary": ("is_primary", "isPrimary", "primary"),
}

_MONEY_FIELDS = {"balance_minor", "amount_minor"}
_DATE_FIELDS = {"date", "date_from", "date_to", "due_date"}
_DATETIME_FIELDS = {"booked_at"}


def to_dto(dto_type: Callable[..., Any], row: dict[str, Any]) -> Any:
    """Универсальный маппинг строки банка в DTO по алиасам полей."""
    values: dict[str, Any] = {}
    for field in _FIELDS[dto_type]:
        key, raw = pick_key(row, *ALIASES.get(field, (field,)))
        if field in _MONEY_FIELDS:
            if key.endswith("_minor"):
                raw = int(raw) if raw is not None else None
            elif raw is not None or dto_type is not DocumentInfo:
                raw = money(raw, field)
        elif field in _DATE_FIELDS:
            raw = as_date(raw, field)
        elif field in _DATETIME_FIELDS:
            raw = as_datetime(raw, field)
        elif field == "is_primary" or field == "needs_review":
            raw = bool(raw) if raw is not None else (field == "is_primary")
        values[field] = raw
    defaults = {f.name: f.default for f in fields(dto_type)
                if f.default is not MISSING and f.default_factory is MISSING}
    for field, value in values.items():
        if value is None and field in defaults:
            values[field] = defaults[field]
    missing = [f for f in ("id", "name", "unp") if f in values and values[f] in (None, "")]
    if missing:
        raise MappingError(f"Отсутствуют обязательные поля: {', '.join(missing)}")
    return dto_type(**values)
