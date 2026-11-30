"""Денежные утилиты. Внутри — копейки (int), наружу — Decimal/строки BYN."""
from decimal import ROUND_HALF_UP, Decimal


def to_minor(amount: Decimal | float | int | str) -> int:
    value = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return int(value * 100)


def from_minor(minor: int) -> Decimal:
    return (Decimal(minor) / 100).quantize(Decimal("0.01"))


def fmt_byn(minor: int) -> str:
    """12345678 -> '123 456,78 BYN' (как в интерфейсе)."""
    value = from_minor(abs(minor))
    whole, frac = f"{value:.2f}".split(".")
    groups = []
    while whole:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    sign = "−" if minor < 0 else ""
    return f"{sign}{' '.join(groups)},{frac} BYN"
