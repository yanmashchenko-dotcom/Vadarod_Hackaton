"""Pydantic-схемы API. Суммы наружу — в BYN (число с 2 знаками)."""
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from .services.classification import Category


class AccountOut(BaseModel):
    id: int
    number: str
    title: str
    currency: str
    balance: float
    is_primary: bool


class BalanceOut(BaseModel):
    accounts: list[AccountOut]
    primary: AccountOut
    total: float
    as_of: datetime


class CounterpartyOut(BaseModel):
    id: int
    name: str
    unp: str
    iban: str
    bank_name: str
    kind: str


class CounterpartyMatch(CounterpartyOut):
    score: float


class CounterpartySearchOut(BaseModel):
    query: str
    matches: list[CounterpartyMatch]
    exact: bool
    ambiguous: bool
    note: str


class TransactionOut(BaseModel):
    id: int
    account_id: int
    booked_at: datetime
    direction: Literal["in", "out"]
    amount: float
    counterparty_id: int | None
    counterparty_name: str
    purpose: str
    category: str | None
    category_title: str
    category_source: str
    category_reason: str
    category_confidence: float
    needs_review: bool
    tax_effect: int
    tax_period: str | None


class TransactionPage(BaseModel):
    items: list[TransactionOut]
    total: int


class PaymentCreate(BaseModel):
    counterparty_id: int
    amount: Decimal = Field(gt=0, le=Decimal("1000000"), decimal_places=2)
    purpose: str = Field(min_length=3, max_length=210)
    tax_period: str | None = Field(default=None, pattern=r"^\d{4}-(\d{2}|Q[1-4])$")
    account_id: int | None = None


class PaymentOut(BaseModel):
    id: int
    status: Literal["pending_confirmation", "executed", "cancelled", "failed"]
    amount: float
    purpose: str
    tax_period: str | None
    counterparty: CounterpartyOut
    account_id: int
    balance_now: float
    balance_after: float
    created_at: datetime
    decided_at: datetime | None
    failure_reason: str | None
    transaction_id: int | None = None


class PaymentCreatedOut(PaymentOut):
    """Ответ на создание платежа. Токен подтверждения нужен только UI — агенту он не передаётся."""

    confirm_token: str


class ConfirmIn(BaseModel):
    token: str = Field(min_length=8)


class CategoryUpdate(BaseModel):
    category: Category
    remember: bool = False
    remember_by: Literal["counterparty", "keyword"] = "counterparty"
    keyword: str | None = Field(default=None, max_length=100)


class CategoryUpdateOut(BaseModel):
    transaction: TransactionOut
    rule_created: bool
    reclassified_ids: list[int]


class TaxStepOut(BaseModel):
    label: str
    value: str
    detail: str


class TaxSummaryOut(BaseModel):
    period_key: str
    period_label: str
    regime: str
    rate_percent: str
    revenue: float
    refunds: float
    base: float
    tax: float
    paid: float
    due: float
    payment_deadline: str
    declaration_deadline: str
    period_closed: bool
    status: str
    excluded_income: float
    review_count: int
    formula: str
    steps: list[TaxStepOut]
    warnings: list[str]
    disclaimer: str


class LedgerRowOut(BaseModel):
    id: int
    date: str
    counterparty: str
    purpose: str
    income: float
    expense: float
    category: str | None
    category_title: str
    tax_effect: int
    needs_review: bool


class LedgerOut(BaseModel):
    period_key: str
    period_label: str
    rows: list[LedgerRowOut]
    income_total: float
    expense_total: float
    base_income: float
    excluded_income: float
    review_count: int


class AuditEventOut(BaseModel):
    id: int
    ts: datetime
    actor: str
    action: str
    entity: str | None
    entity_id: int | None
    summary: str
    details: dict
    conversation_id: str | None


class CategoryOut(BaseModel):
    id: str
    title: str
    direction: str
    tax_effect: int
    base_note: str
