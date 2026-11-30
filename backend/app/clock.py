"""Единая точка получения текущего времени (можно зафиксировать для демо и тестов)."""
from datetime import date, datetime

from .config import get_settings


def now() -> datetime:
    fixed = get_settings().demo_today
    if fixed:
        d = date.fromisoformat(fixed)
        t = datetime.now().time()
        return datetime.combine(d, t)
    return datetime.now()


def today() -> date:
    return now().date()
