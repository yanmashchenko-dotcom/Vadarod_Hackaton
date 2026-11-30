"""Налоговые периоды: месяц (2026-11) или квартал (2026-Q4)."""
import re
from dataclasses import dataclass
from datetime import date

MONTHS_NOM = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август",
              "сентябрь", "октябрь", "ноябрь", "декабрь"]


@dataclass(frozen=True)
class Period:
    key: str  # 2026-11 | 2026-Q4
    start: date  # включительно
    end: date  # не включительно
    label: str

    @property
    def month_keys(self) -> list[str]:
        keys, d = [], self.start
        while d < self.end:
            keys.append(f"{d.year}-{d.month:02d}")
            d = _add_months(d, 1)
        return keys

    def contains(self, d: date) -> bool:
        return self.start <= d < self.end


def _add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    return date(d.year + m // 12, m % 12 + 1, 1)


def month_period(year: int, month: int) -> Period:
    start = date(year, month, 1)
    return Period(f"{year}-{month:02d}", start, _add_months(start, 1), f"{MONTHS_NOM[month - 1]} {year}")


def quarter_period(year: int, quarter: int) -> Period:
    start = date(year, 3 * (quarter - 1) + 1, 1)
    return Period(f"{year}-Q{quarter}", start, _add_months(start, 3), f"{quarter} квартал {year}")


def parse_period(value: str) -> Period:
    value = value.strip().upper()
    if m := re.fullmatch(r"(\d{4})-(\d{2})", value):
        year, month = int(m[1]), int(m[2])
        if not 1 <= month <= 12:
            raise ValueError(f"Некорректный месяц: {value}")
        return month_period(year, month)
    if m := re.fullmatch(r"(\d{4})-Q([1-4])", value):
        return quarter_period(int(m[1]), int(m[2]))
    raise ValueError(f"Период должен быть в формате ГГГГ-ММ или ГГГГ-QN, получено: {value}")


def period_of(d: date, kind: str) -> Period:
    if kind == "quarter":
        return quarter_period(d.year, (d.month - 1) // 3 + 1)
    return month_period(d.year, d.month)


def previous_period(p: Period, kind: str) -> Period:
    prev_day = date.fromordinal(p.start.toordinal() - 1)
    return period_of(prev_day, kind)
