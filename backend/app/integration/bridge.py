"""Мост между DTO банка и локальными моделями приложения.

Нужен только для платёжных сценариев: черновик платежа в локальной БД ссылается
на контрагента. В API-режиме контрагент подтягивается из банка по требованию,
а не копируется пачкой при старте.
"""
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Account, Counterparty
from ..services.money import from_minor
from .models import AccountInfo, CounterpartyInfo, DocumentInfo, TransactionInfo


def account_dict(info: AccountInfo) -> dict[str, Any]:
    return {
        "id": info.id, "number": info.number, "title": info.title,
        "currency": info.currency, "balance": float(from_minor(info.balance_minor)),
        "is_primary": info.is_primary,
    }


def transaction_dict(info: TransactionInfo) -> dict[str, Any]:
    return {
        "id": info.id,
        "date": info.booked_at.date().isoformat(),
        "direction": info.direction,
        "amount_byn": float(from_minor(info.amount_minor)),
        "counterparty": info.counterparty_name,
        "purpose": info.purpose,
        "category": info.category,
        "category_title": info.category or "Без категории",
        "category_reason": "Категория из банковского источника",
        "needs_review": info.needs_review,
        "source": "bank",
    }


def counterparty_dict(info: CounterpartyInfo) -> dict[str, Any]:
    return {
        "id": info.id, "name": info.name, "unp": info.unp, "iban": info.iban,
        "bank_name": info.bank_name, "kind": info.kind,
    }


def document_dict(info: DocumentInfo) -> dict[str, Any]:
    return {
        "id": info.id, "client_id": info.client_id, "docType": info.doc_type,
        "number": info.number, "status": info.status,
        "created_at": info.date.isoformat() if info.date else None,
        "attributes": info.details or {},
    }


def ensure_local_accounts(db: Session, accounts: list[AccountInfo]) -> list[Account]:
    """Готовит минимальный локальный контекст для черновика платежа.

    Это не зеркало банковских данных: в API-режиме локальная БД не содержит
    выписку. Счёт нужен только потому, что черновик, OTP и аудит — состояние
    приложения. Баланс берётся из банка в момент подготовки черновика.
    """
    result: list[Account] = []
    for info in accounts:
        existing = db.scalar(select(Account).where(Account.number == info.number))
        if existing is None:
            existing = Account(
                number=info.number, title=info.title or "Расчётный счёт",
                currency=info.currency or "BYN", balance_minor=info.balance_minor,
                is_primary=info.is_primary,
            )
            db.add(existing)
            db.flush()
        else:
            # Локальный остаток мог измениться после демо-платежа: не перетираем
            # его ответом банка, пока оплата имитируется локально.
            existing.title = info.title or existing.title
            existing.is_primary = info.is_primary
        result.append(existing)
    return result


def ensure_local_counterparty(db: Session, info: CounterpartyInfo) -> Counterparty:
    """Находит или создаёт локальную карточку контрагента для черновика платежа."""
    existing = db.scalar(select(Counterparty).where(
        Counterparty.unp == info.unp, Counterparty.iban == info.iban,
    ))
    if existing is not None:
        return existing
    cp = Counterparty(name=info.name, unp=info.unp or "000000000", iban=info.iban,
                      bank_name=info.bank_name or "Банк клиента", kind=info.kind or "supplier")
    db.add(cp)
    db.flush()
    return cp


def parse_amount(value: Any) -> int:
    from .mapping import money
    return money(value, "amount")


def parse_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
