"""Pydantic-схемы API. Суммы наружу — в BYN (число с 2 знаками)."""
from datetime import date, datetime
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
    source: str


class TransactionPage(BaseModel):
    items: list[TransactionOut]
    total: int


class PaymentCreate(BaseModel):
    counterparty_id: int
    amount: Decimal = Field(gt=0, le=Decimal("1000000"), decimal_places=2)
    purpose: str = Field(min_length=3, max_length=210)
    tax_period: str | None = Field(default=None, pattern=r"^\d{4}-(\d{2}|Q[1-4])$")
    account_id: int | None = None


class PaymentRisk(BaseModel):
    horizon_days: int
    planned_outflows: float
    tax_due: float
    tax_reserved: float
    safe_amount: float
    shortfall: float
    can_pay_now: float
    partial_available: bool = False
    remaining: float
    deferred_date: date | None = None
    explanation: str


class DecisionReceipt(BaseModel):
    payment_id: int
    transaction_id: int
    transaction_ids: list[int] = Field(default_factory=list)
    amount: float
    counterparty: str
    purpose: str
    request: str
    steps: list[str]
    reason: str
    executed_at: datetime


class TaxReserveSuggestion(BaseModel):
    transaction_id: int
    date: datetime
    counterparty: str
    income: float
    amount: float
    rate_percent: str


class InvoiceOut(BaseModel):
    id: int
    number: str
    date: datetime
    counterparty: CounterpartyOut
    amount: float
    purpose: str


class SalaryItemOut(BaseModel):
    counterparty: CounterpartyOut
    amount: float


class CounterpartyCheck(BaseModel):
    status: Literal["high", "unknown", "none_found"]
    warning: str
    source: str


class PaymentOut(BaseModel):
    id: int
    status: Literal["draft", "awaiting_otp", "pending_confirmation", "executed", "cancelled", "failed"]
    amount: float
    purpose: str
    tax_period: str | None
    counterparty: CounterpartyOut
    account_id: int
    balance_now: float
    balance_before: float | None = None
    balance_after: float
    created_at: datetime
    decided_at: datetime | None
    failure_reason: str | None
    transaction_id: int | None = None
    risk: PaymentRisk | None = None
    deferred_amount: float = 0
    deferred_date: date | None = None
    receipt: DecisionReceipt | None = None
    invoices: list[InvoiceOut] = Field(default_factory=list)
    salary_items: list[SalaryItemOut] = Field(default_factory=list)
    counterparty_checks: list[CounterpartyCheck] = Field(default_factory=list)


class PaymentCreatedOut(PaymentOut):
    """Ответ на создание платежа. Токен подтверждения нужен только UI — агенту он не передаётся."""

    confirm_token: str


class OtpSentOut(BaseModel):
    payment_id: int
    status: str
    channels: list[str]
    """Маскированные получатели. Сам код в ответе отсутствует."""
    recipients: list[str]
    expires_in_seconds: int


class DraftToken(BaseModel):
    token: str = Field(min_length=8)


class ConfirmIn(DraftToken):
    otp: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$", description="Код из письма или Telegram")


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


class DocumentOut(BaseModel):
    id: int
    client_id: int
    docType: str
    status: Literal["Черновик", "Принят банком", "Исполнен", "Отклонен"]
    number: str
    attributes: dict[str, str]
    payment_id: int | None = None
    created_at: datetime
    updated_at: datetime


class DocumentCreateIn(BaseModel):
    docType: str = Field(default="PAYDOCBY", pattern=r"^PAYDOCBY$")
    attributes: dict[str, str] = Field(default_factory=dict)


class DocumentPatchIn(BaseModel):
    attributes: dict[str, str] = Field(min_length=1)


class DocumentSignIn(BaseModel):
    signType: Literal["OTP_SMS"] = "OTP_SMS"
    signature: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$", description="Код из письма или Telegram")


class ForecastOut(BaseModel):
    balance: float
    horizon_days: int
    as_of: str
    planned_outflows: list[dict]
    planned_total: float
    tax_due: float
    expected_inflow: float
    expected_inflows: list[dict] = Field(default_factory=list)
    projected_balance: float
    verdict: str
    facts: list[str]
    assumptions: list[str]
    gaps: list[str]
    formula: str
