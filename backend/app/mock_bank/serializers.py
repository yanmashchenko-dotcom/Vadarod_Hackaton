"""ORM/доменные объекты → Pydantic-схемы ответа."""
from sqlalchemy.orm import Session

from ..models import Account, Counterparty, Payment, Transaction
from ..schemas import (
    AccountOut,
    CounterpartyOut,
    LedgerOut,
    LedgerRowOut,
    PaymentCreatedOut,
    PaymentOut,
    TaxStepOut,
    TaxSummaryOut,
    TransactionOut,
)
from ..services.classification import CATEGORIES, Category
from ..services.ledger import Ledger
from ..services.money import from_minor
from ..services.tax import TaxSummary
from . import service


def byn(minor: int) -> float:
    return float(from_minor(minor))


def account_out(a: Account) -> AccountOut:
    return AccountOut(id=a.id, number=a.number, title=a.title, currency=a.currency,
                      balance=byn(a.balance_minor), is_primary=a.is_primary)


def counterparty_out(c: Counterparty) -> CounterpartyOut:
    return CounterpartyOut(id=c.id, name=c.name, unp=c.unp, iban=c.iban, bank_name=c.bank_name, kind=c.kind)


def transaction_out(t: Transaction) -> TransactionOut:
    cat = Category(t.category) if t.category else None
    effect = 0 if (cat is None or t.needs_review) else CATEGORIES[cat].tax_effect
    return TransactionOut(
        id=t.id, account_id=t.account_id, booked_at=t.booked_at, direction=t.direction, amount=byn(t.amount_minor),
        counterparty_id=t.counterparty_id, counterparty_name=t.counterparty_name, purpose=t.purpose,
        category=t.category, category_title=CATEGORIES[cat].title if cat else "Требует проверки",
        category_source=t.category_source, category_reason=t.category_reason,
        category_confidence=t.category_confidence, needs_review=t.needs_review, tax_effect=effect,
        tax_period=t.tax_period,
    )


def payment_out(db: Session, p: Payment, *, with_token: bool = False) -> PaymentOut:
    account = service.get_account(db, p.account_id)
    pending = p.status == "pending_confirmation"
    balance_after = account.balance_minor - p.amount_minor if pending else account.balance_minor
    data = dict(
        id=p.id, status=p.status, amount=byn(p.amount_minor), purpose=p.purpose, tax_period=p.tax_period,
        counterparty=counterparty_out(p.counterparty), account_id=p.account_id, balance_now=byn(account.balance_minor),
        balance_after=byn(balance_after), created_at=p.created_at, decided_at=p.decided_at,
        failure_reason=p.failure_reason, transaction_id=service.payment_transaction_id(db, p),
    )
    if with_token:
        return PaymentCreatedOut(**data, confirm_token=p.confirm_token)
    return PaymentOut(**data)


def tax_out(s: TaxSummary) -> TaxSummaryOut:
    return TaxSummaryOut(
        period_key=s.period_key, period_label=s.period_label, regime=s.regime, rate_percent=s.rate_percent,
        revenue=byn(s.revenue_minor), refunds=byn(s.refunds_minor), base=byn(s.base_minor), tax=byn(s.tax_minor),
        paid=byn(s.paid_minor), due=byn(s.due_minor), payment_deadline=s.payment_deadline,
        declaration_deadline=s.declaration_deadline, period_closed=s.period_closed, status=s.status,
        excluded_income=byn(s.excluded_income_minor), review_count=s.review_count, formula=s.formula,
        steps=[TaxStepOut(label=x.label, value=x.value, detail=x.detail) for x in s.steps],
        warnings=s.warnings, disclaimer=s.disclaimer,
    )


def ledger_out(lg: Ledger) -> LedgerOut:
    return LedgerOut(
        period_key=lg.period_key, period_label=lg.period_label,
        rows=[LedgerRowOut(id=r.id, date=r.date, counterparty=r.counterparty, purpose=r.purpose,
                           income=byn(r.income_minor), expense=byn(r.expense_minor), category=r.category,
                           category_title=r.category_title, tax_effect=r.tax_effect, needs_review=r.needs_review)
              for r in lg.rows],
        income_total=byn(lg.income_total_minor), expense_total=byn(lg.expense_total_minor),
        base_income=byn(lg.base_income_minor), excluded_income=byn(lg.excluded_income_minor),
        review_count=lg.review_count,
    )
