"""Параметры налогового режима ИП.

TODO: проверить по актуальным правилам для ИП в РБ (ставка УСН, периодичность,
сроки подачи декларации и уплаты). Значения ниже — заглушки для прототипа.
"""
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class TaxConfig:
    regime: str = "УСН"
    regime_title: str = "Упрощённая система налогообложения (с выручки)"
    rate: Decimal = Decimal("0.06")  # TODO: проверить по актуальным правилам для ИП в РБ
    period: str = "month"  # month | quarter. TODO: проверить по актуальным правилам для ИП в РБ
    declaration_day: int = 20  # TODO: проверить по актуальным правилам для ИП в РБ
    payment_day: int = 22  # TODO: проверить по актуальным правилам для ИП в РБ
    tax_authority_unp: str = "100000017"


TAX_CONFIG = TaxConfig()
