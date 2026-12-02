"""Демонстрационные компании и правила оценки первого перевода."""
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import clock
from ..models import Counterparty, Transaction


@dataclass(frozen=True)
class SupplierProfile:
    name: str
    iban: str
    rating: float
    registered_on: date


DEMO_SUPPLIERS = {
    "199004001": SupplierProfile("ООО «Меридиан Старт»", "BY00RISK00000000000000004001", 2.1, date(2026, 8, 2)),
    "199004002": SupplierProfile("ООО «Рубеж Снаб»", "BY00RISK00000000000000004002", 4.2, date(2026, 4, 2)),
    "199004003": SupplierProfile("ООО «Горизонт Сервис»", "BY00RISK00000000000000004003", 4.7, date(2021, 12, 2)),
}


def seed_suppliers(db: Session) -> None:
    numbers = {profile.iban for profile in DEMO_SUPPLIERS.values()}
    existing = set(db.scalars(select(Counterparty.iban).where(Counterparty.iban.in_(numbers))))
    for unp, profile in DEMO_SUPPLIERS.items():
        if profile.iban not in existing:
            db.add(Counterparty(name=profile.name, unp=unp, iban=profile.iban,
                                bank_name="Демобанк RISK", kind="supplier"))


def assessment(cp: Counterparty) -> tuple[bool, str] | None:
    profile = DEMO_SUPPLIERS.get(cp.unp)
    if profile is None or profile.iban != cp.iban:
        return None
    today = clock.today()
    registered = profile.registered_on
    months = max(0, (today.year - registered.year) * 12 + today.month - registered.month
                 - (today.day < registered.day))
    reasons = []
    if profile.rating < 3:
        reasons.append("оценка ниже 3 из 5")
    if months < 12:
        reasons.append("компания работает меньше года")
    rating = str(profile.rating).replace(".", ",")
    text = (f"{profile.name} — оценка {rating} из 5, "
            f"работает с {registered:%d.%m.%Y} ({months} мес.).")
    if reasons:
        text += f" Причины повышенного риска — {', '.join(reasons)}."
    return bool(reasons), text


def first_payment_warning(db: Session, counterparty_id: int) -> str | None:
    cp = db.get(Counterparty, counterparty_id)
    if cp is None:
        return None
    result = assessment(cp)
    if result is None or not result[0]:
        return None
    previous_transfer = db.scalar(select(Transaction.id).where(
        Transaction.counterparty_id == cp.id, Transaction.direction == "out",
    ).limit(1))
    return result[1] if previous_transfer is None else None
