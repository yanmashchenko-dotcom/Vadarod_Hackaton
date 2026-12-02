"""Платёжный календарь и прогноз выручки по истории."""
from calendar import monthrange
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select

from .. import clock
from ..mock_bank import service as bank_service
from ..models import Invoice, PlannedOutflow, Transaction
from .money import fmt_byn, from_minor
from .periods import period_of, previous_period
from .tax import compute_tax
from .tax_config import TAX_CONFIG


def planned_payments(db, today: date, end: date, excluded_invoices: list[int] | None = None) -> list[dict]:
    rows = []
    for item in db.scalars(select(PlannedOutflow).where(
        PlannedOutflow.due_date <= datetime.combine(end, time.max), PlannedOutflow.source != "tax",
    )):
        due = item.due_date.date()
        if item.source in {"history", "demo_schedule"}:
            year, month = (today.year, today.month) if due < today else (due.year, due.month)
            while date(year, month, 1) <= end:
                occurrence = date(year, month, min(due.day, monthrange(year, month)[1]))
                if max(today, due) <= occurrence <= end:
                    rows.append(dict(title=item.title, date=occurrence, minor=item.amount_minor,
                                     source=item.source, kind="assumption"))
                year, month = year + (month == 12), month % 12 + 1
        else:
            rows.append(dict(title=item.title, date=due, minor=item.amount_minor,
                             source=item.source, kind="assumption"))

    paid = select(Transaction.invoice_id).where(Transaction.invoice_id.is_not(None))
    for invoice in db.scalars(select(Invoice).where(
        Invoice.received_at <= datetime.combine(today, time.max),
        Invoice.id.not_in(paid), Invoice.id.not_in(excluded_invoices or []),
    )):
        rows.append(dict(title=f"Счёт №{invoice.number} · {invoice.counterparty.name}", date=today,
                         minor=invoice.amount_minor, source="invoice", kind="fact"))

    entries = bank_service.ledger_entries(db)
    period = period_of(today, TAX_CONFIG.period)
    for _ in range(13):
        summary = compute_tax(entries, period, TAX_CONFIG, today)
        due = date.fromisoformat(summary.payment_deadline)
        if summary.due_minor > 0 and due <= end:
            rows.append(dict(title=f"Налог УСН за {summary.period_label}", date=due, minor=summary.due_minor,
                             source="tax_api", kind="fact"))
        period = previous_period(period, TAX_CONFIG.period)
    return sorted(rows, key=lambda row: row["date"])


def expected_revenue(db, today: date, end: date) -> list[tuple[date, int]]:
    month_start = today.replace(day=1)
    month_index = today.year * 12 + today.month - 1 - 3
    history_start = datetime(month_index // 12, month_index % 12 + 1, 1)
    total = db.scalar(select(func.sum(Transaction.amount_minor)).where(
        Transaction.direction == "in", Transaction.category == "revenue",
        Transaction.booked_at >= history_start,
        Transaction.booked_at < datetime.combine(month_start, time.min),
    )) or 0
    monthly = total // 3
    dates = []
    while monthly > 0 and month_start <= end:
        month_days = monthrange(month_start.year, month_start.month)[1]
        month_end = month_start.replace(day=month_days)
        covered = (month_end - max(today, month_start)).days + 1
        if month_end <= end and covered * monthly // month_days > 0:
            dates.append((month_end, covered * monthly // month_days))
        month_start = month_end + timedelta(days=1)
    return dates


def forecast(db, horizon_days: int = 30) -> dict:
    today = clock.today()
    balance = bank_service.primary_account(db).balance_minor
    end = today + timedelta(days=horizon_days)
    payments = planned_payments(db, today, end)
    planned = sum(row["minor"] for row in payments)
    tax = sum(row["minor"] for row in payments if row["source"] == "tax_api")
    incoming = expected_revenue(db, today, end)
    revenue = sum(amount for _, amount in incoming)
    projected = balance - planned + revenue
    return {
        "balance": float(from_minor(balance)),
        "horizon_days": horizon_days,
        "as_of": today.isoformat(),
        "planned_outflows": [
            dict(title=row["title"], date=row["date"].isoformat(), amount=float(from_minor(row["minor"])),
                 source=row["source"], kind=row["kind"]) for row in payments
        ],
        "planned_total": float(from_minor(planned)),
        "tax_due": float(from_minor(tax)),
        "expected_inflow": float(from_minor(revenue)),
        "expected_inflows": [dict(date=day.isoformat(), amount=float(from_minor(amount))) for day, amount in incoming],
        "projected_balance": float(from_minor(projected)),
        "verdict": ("Хватит" if projected >= 0 else "Не хватит") + f" с учётом допущения о выручке: {fmt_byn(projected)}",
        "facts": [
            f"Остаток на счёте: {fmt_byn(balance)} (данные баланса на {today.isoformat()}).",
            f"Плановые списания и налог по доступным данным: {fmt_byn(planned)}.",
        ],
        "assumptions": [
            "Допущение: выручка оценена по трём полным месяцам и условно поставлена на конец каждого месяца.",
            "Счета без срока оплаты считаются обязательствами на сегодня. Даты регулярных платежей могут сдвинуться.",
        ],
        "gaps": [
            *([] if incoming else ["В пределах горизонта нет прогнозируемых дат поступления выручки."]),
            *([] if payments else ["В пределах горизонта нет данных об обязательных платежах. Свободный остаток может быть завышен."]),
        ],
        "formula": f"{balance / 100:.2f} − {planned / 100:.2f} + {revenue / 100:.2f} = {projected / 100:.2f} BYN",
    }
