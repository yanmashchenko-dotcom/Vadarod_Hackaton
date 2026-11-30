"""Расчёт налога УСН. Чистые функции: вход — операции и конфиг, выход — расчёт с шагами."""
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from .classification import Category
from .ledger import LedgerEntry, build_ledger
from .money import fmt_byn
from .periods import Period, parse_period, period_of, previous_period
from .tax_config import TaxConfig

DISCLAIMER = "Расчёт — подсказка, не юридическая консультация."


@dataclass
class TaxStep:
    label: str
    value: str
    detail: str = ""


@dataclass
class TaxSummary:
    period_key: str
    period_label: str
    regime: str
    rate_percent: str
    revenue_minor: int
    refunds_minor: int
    base_minor: int
    tax_minor: int
    paid_minor: int
    due_minor: int
    payment_deadline: str
    declaration_deadline: str
    period_closed: bool
    status: str  # paid | due | overdue | in_progress | nothing_due
    excluded_income_minor: int
    review_count: int
    formula: str
    steps: list[TaxStep] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    disclaimer: str = DISCLAIMER


def round_minor(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def deadlines(period: Period, cfg: TaxConfig) -> tuple[date, date]:
    """Срок декларации и уплаты: в месяце, следующем за периодом."""
    nxt = period.end
    return date(nxt.year, nxt.month, cfg.declaration_day), date(nxt.year, nxt.month, cfg.payment_day)


def tax_paid_for(entries: list[LedgerEntry], period: Period) -> int:
    keys = set(period.month_keys) | {period.key}
    return sum(
        e.amount_minor
        for e in entries
        if e.category == Category.TAX and e.direction == "out" and e.tax_period in keys
    )


def compute_tax(entries: list[LedgerEntry], period: Period, cfg: TaxConfig, today: date) -> TaxSummary:
    ledger = build_ledger(entries, period)
    revenue = sum(r.income_minor for r in ledger.rows if r.tax_effect > 0)
    refunds = sum(r.expense_minor for r in ledger.rows if r.tax_effect < 0)
    base = max(0, revenue - refunds)
    tax = round_minor(Decimal(base) * cfg.rate)
    paid = tax_paid_for(entries, period)
    due = max(0, tax - paid)
    decl, pay = deadlines(period, cfg)
    closed = today >= period.end
    rate_pct = f"{(cfg.rate * 100).normalize()}"

    if not closed:
        status = "in_progress"
    elif due == 0:
        status = "paid" if tax > 0 else "nothing_due"
    elif today > pay:
        status = "overdue"
    else:
        status = "due"

    revenue_count = sum(1 for r in ledger.rows if r.tax_effect > 0)
    steps = [
        TaxStep("Выручка в базе", fmt_byn(revenue), f"{revenue_count} поступлений от клиентов за {period.label}"),
        TaxStep("Возвраты покупателям", f"− {fmt_byn(refunds)}", "уменьшают налоговую базу"),
        TaxStep("Налоговая база", fmt_byn(base), "выручка − возвраты"),
        TaxStep(f"Ставка {cfg.regime}", f"{rate_pct}%", "из конфигурации (TODO: проверить актуальную ставку)"),
        TaxStep("Налог за период", fmt_byn(tax), f"{fmt_byn(base)} × {rate_pct}%, округление до копеек"),
        TaxStep("Уже уплачено", f"− {fmt_byn(paid)}", "платежи в инспекцию за этот период"),
        TaxStep("К уплате", fmt_byn(due), f"срок уплаты до {pay.strftime('%d.%m.%Y')}"),
    ]
    warnings = []
    if ledger.excluded_income_minor:
        warnings.append(
            f"Не включено в базу {fmt_byn(ledger.excluded_income_minor)}: возвраты, переводы между своими счетами, собственные средства."
        )
    if ledger.review_count:
        warnings.append(
            f"{ledger.review_count} операц. требуют проверки категории и пока не учтены в расчёте."
        )
    if not closed:
        warnings.append("Период ещё не закончился — сумма предварительная.")

    return TaxSummary(
        period_key=period.key,
        period_label=period.label,
        regime=cfg.regime,
        rate_percent=rate_pct,
        revenue_minor=revenue,
        refunds_minor=refunds,
        base_minor=base,
        tax_minor=tax,
        paid_minor=paid,
        due_minor=due,
        payment_deadline=pay.isoformat(),
        declaration_deadline=decl.isoformat(),
        period_closed=closed,
        status=status,
        excluded_income_minor=ledger.excluded_income_minor,
        review_count=ledger.review_count,
        formula=f"({fmt_byn(revenue)} − {fmt_byn(refunds)}) × {rate_pct}% − {fmt_byn(paid)} = {fmt_byn(due)}",
        steps=steps,
        warnings=warnings,
    )


def compute_tax_for(entries: list[LedgerEntry], period_key: str, cfg: TaxConfig, today: date) -> TaxSummary:
    return compute_tax(entries, parse_period(period_key), cfg, today)


def nearest_due(entries: list[LedgerEntry], cfg: TaxConfig, today: date, lookback: int = 12) -> TaxSummary:
    """Ближайший неоплаченный закрытый период (самый ранний долг), иначе — текущий период."""
    current = period_of(today, cfg.period)
    p = previous_period(current, cfg.period)
    unpaid: list[TaxSummary] = []
    for _ in range(lookback):
        if not any(p.contains(e.booked_at.date()) for e in entries):
            break
        s = compute_tax(entries, p, cfg, today)
        if s.due_minor > 0:
            unpaid.append(s)
        p = previous_period(p, cfg.period)
    if unpaid:
        return unpaid[-1]  # самый ранний
    return compute_tax(entries, current, cfg, today)


__all__ = ["TaxSummary", "TaxStep", "compute_tax", "compute_tax_for", "nearest_due", "deadlines"]
