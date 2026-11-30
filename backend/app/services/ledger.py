"""Книга доходов и расходов (чистые функции)."""
from dataclasses import dataclass, field
from datetime import datetime

from .classification import CATEGORIES, Category
from .periods import Period


@dataclass(frozen=True)
class LedgerEntry:
    id: int
    booked_at: datetime
    direction: str
    amount_minor: int
    category: str | None
    counterparty_name: str
    purpose: str
    tax_period: str | None = None
    needs_review: bool = False

    @property
    def tax_effect(self) -> int:
        if self.category is None or self.needs_review:
            return 0
        return CATEGORIES[Category(self.category)].tax_effect


@dataclass
class LedgerRow:
    id: int
    date: str
    counterparty: str
    purpose: str
    income_minor: int
    expense_minor: int
    category: str | None
    category_title: str
    tax_effect: int
    needs_review: bool


@dataclass
class Ledger:
    period_key: str
    period_label: str
    rows: list[LedgerRow] = field(default_factory=list)
    income_total_minor: int = 0
    expense_total_minor: int = 0
    base_income_minor: int = 0  # доходы, учитываемые в базе (с учётом возвратов покупателям)
    excluded_income_minor: int = 0  # поступления вне базы
    review_count: int = 0


def entries_in(entries: list[LedgerEntry], period: Period) -> list[LedgerEntry]:
    return sorted((e for e in entries if period.contains(e.booked_at.date())), key=lambda e: e.booked_at)


def build_ledger(entries: list[LedgerEntry], period: Period) -> Ledger:
    ledger = Ledger(period.key, period.label)
    for e in entries_in(entries, period):
        income = e.amount_minor if e.direction == "in" else 0
        expense = e.amount_minor if e.direction == "out" else 0
        title = CATEGORIES[Category(e.category)].title if e.category else "Требует проверки"
        ledger.rows.append(
            LedgerRow(e.id, e.booked_at.date().isoformat(), e.counterparty_name, e.purpose,
                      income, expense, e.category, title, e.tax_effect, e.needs_review)
        )
        ledger.income_total_minor += income
        ledger.expense_total_minor += expense
        ledger.base_income_minor += e.tax_effect * e.amount_minor
        if e.direction == "in" and e.tax_effect == 0 and not e.needs_review:
            ledger.excluded_income_minor += income
        if e.needs_review:
            ledger.review_count += 1
    return ledger
