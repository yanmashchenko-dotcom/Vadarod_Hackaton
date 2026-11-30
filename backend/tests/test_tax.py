from datetime import date, datetime

import pytest

from app.services.ledger import LedgerEntry, build_ledger
from app.services.periods import month_period, parse_period
from app.services.tax import compute_tax, nearest_due
from app.services.tax_config import TaxConfig

CFG = TaxConfig()


def e(i, day, direction, amount, category, month=11, tax_period=None, review=False):
    return LedgerEntry(i, datetime(2026, month, day, 12), direction, amount, category, "X", "назначение",
                       tax_period, review)


NOV = [
    e(1, 3, "in", 1_000_00, "revenue"),
    e(2, 5, "in", 500_00, "revenue"),
    e(3, 6, "in", 2_000_00, "own_transfer"),
    e(4, 7, "in", 300_00, "own_funds"),
    e(5, 8, "in", 150_00, "supplier_refund"),
    e(6, 9, "out", 100_00, "refund_to_client"),
    e(7, 10, "out", 700_00, "expense"),
    e(8, 11, "in", 999_00, None, review=True),
    e(9, 15, "out", 50_00, "tax", tax_period="2026-10"),
]


def test_base_includes_only_revenue_minus_client_refunds():
    s = compute_tax(NOV, month_period(2026, 11), CFG, date(2026, 12, 2))
    assert s.revenue_minor == 1_500_00
    assert s.refunds_minor == 100_00
    assert s.base_minor == 1_400_00
    assert s.tax_minor == 84_00  # 1400 × 6%
    assert s.excluded_income_minor == 2_000_00 + 300_00 + 150_00
    assert s.review_count == 1
    assert s.status == "due"
    assert s.payment_deadline == "2026-12-22"


def test_rounding_half_up_to_kopecks():
    entries = [e(1, 1, "in", 1_234_58, "revenue")]  # 1234.58 × 6% = 74.0748
    s = compute_tax(entries, month_period(2026, 11), CFG, date(2026, 12, 2))
    assert s.tax_minor == 74_07
    entries = [e(1, 1, "in", 25, "revenue")]  # 0.25 × 6% = 0.015 → 0.02
    assert compute_tax(entries, month_period(2026, 11), CFG, date(2026, 12, 2)).tax_minor == 2


def test_paid_tax_is_subtracted_and_status():
    entries = [e(1, 3, "in", 1_000_00, "revenue", month=10), e(2, 20, "out", 60_00, "tax", tax_period="2026-10")]
    s = compute_tax(entries, month_period(2026, 10), CFG, date(2026, 12, 2))
    assert s.tax_minor == 60_00 and s.paid_minor == 60_00 and s.due_minor == 0
    assert s.status == "paid"


def test_overdue_and_in_progress():
    entries = [e(1, 3, "in", 1_000_00, "revenue", month=10), e(2, 3, "in", 1_000_00, "revenue", month=12)]
    assert compute_tax(entries, month_period(2026, 10), CFG, date(2026, 12, 2)).status == "overdue"
    s = compute_tax(entries, month_period(2026, 12), CFG, date(2026, 12, 2))
    assert s.status == "in_progress"
    assert any("предварительная" in w for w in s.warnings)


def test_negative_base_is_clamped_to_zero():
    entries = [e(1, 3, "in", 100_00, "revenue"), e(2, 4, "out", 300_00, "refund_to_client")]
    s = compute_tax(entries, month_period(2026, 11), CFG, date(2026, 12, 2))
    assert s.base_minor == 0 and s.tax_minor == 0 and s.status == "nothing_due"


def test_quarter_period():
    entries = [e(1, 3, "in", 1_000_00, "revenue", month=10), e(2, 3, "in", 1_000_00, "revenue", month=11)]
    s = compute_tax(entries, parse_period("2026-Q4"), CFG, date(2027, 1, 5))
    assert s.base_minor == 2_000_00
    assert s.payment_deadline == "2027-01-22"


def test_explanation_steps_and_formula():
    s = compute_tax(NOV, month_period(2026, 11), CFG, date(2026, 12, 2))
    labels = [step.label for step in s.steps]
    assert labels[0] == "Выручка в базе" and labels[-1] == "К уплате"
    assert "× 6%" in s.formula
    assert "не юридическая консультация" in s.disclaimer


def test_nearest_due_returns_earliest_unpaid():
    entries = [
        e(1, 3, "in", 1_000_00, "revenue", month=9),
        e(2, 3, "in", 1_000_00, "revenue", month=10),
        e(3, 3, "in", 1_000_00, "revenue", month=11),
        e(4, 20, "out", 60_00, "tax", month=10, tax_period="2026-09"),
    ]
    s = nearest_due(entries, CFG, date(2026, 12, 2))
    assert s.period_key == "2026-10"


@pytest.mark.parametrize("bad", ["2026-13", "ноябрь", "2026-Q5", ""])
def test_parse_period_rejects_garbage(bad):
    with pytest.raises(ValueError):
        parse_period(bad)


def test_ledger_totals():
    lg = build_ledger(NOV, month_period(2026, 11))
    assert lg.income_total_minor == 1_000_00 + 500_00 + 2_000_00 + 300_00 + 150_00 + 999_00
    assert lg.expense_total_minor == 100_00 + 700_00 + 50_00
    assert lg.base_income_minor == 1_400_00
    assert [r.id for r in lg.rows] == list(range(1, 10))
