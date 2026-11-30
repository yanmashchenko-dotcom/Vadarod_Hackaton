"""Демо-данные: 2 своих счёта, 8 контрагентов, ~50 операций за 3 полных месяца до сегодняшнего.

Специально включены сложные случаи: возврат от поставщика, возврат покупателю,
переводы между своими счетами, пополнение собственными средствами, вывод на
личную карту, неоднозначные поступления и два похожих контрагента
(«Ромашка» и «Ромашка-Плюс»). Генерация детерминирована (seed=42).
"""
import random
from datetime import date, datetime, time

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, clock
from .mock_bank import service
from .models import Account, Counterparty
from .services import tax as tax_service
from .services.money import fmt_byn, to_minor
from .services.periods import month_period
from .services.tax_config import TAX_CONFIG

COUNTERPARTIES = [
    # name, unp, kind
    ("ООО «Ромашка»", "191234567", "supplier"),
    ("ООО «Ромашка-Плюс»", "191234575", "supplier"),
    ("ООО «ТехноСфера»", "192345678", "client"),
    ("ЧУП «Альфа Дизайн»", "193456789", "client"),
    ("ИП Ковалёв А.С.", "194567890", "client"),
    ("ООО «Офис Сервис»", "195678901", "supplier"),
    ("Инспекция МНС по Октябрьскому району г. Минска", TAX_CONFIG.tax_authority_unp, "tax_authority"),
    ("Личная карта владельца", "000000000", "own"),
]


def _iban(i: int) -> str:
    return f"BY{20 + i:02d}ALFA3012{i:04d}{i * 7919 % 10**12:012d}"


def _months_before(today: date, n: int) -> list[tuple[int, int]]:
    result, y, m = [], today.year, today.month
    for _ in range(n):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        result.insert(0, (y, m))
    return result


def _at(y: int, m: int, d: int, hour: int = 11) -> datetime:
    return datetime.combine(date(y, m, d), time(hour, 15))


def seed(db: Session) -> None:
    if db.scalar(select(Account.id).limit(1)) is not None:
        return
    rnd = random.Random(42)
    today = clock.today()

    main = Account(number="BY27ALFA30122E47610010270000", title="Текущий счёт ИП", balance_minor=to_minor(4200),
                   is_primary=True)
    savings = Account(number="BY63ALFA30142E47610020270000", title="Накопительный счёт", balance_minor=to_minor(3000))
    db.add_all([main, savings])

    cps = {}
    for i, (name, unp, kind) in enumerate(COUNTERPARTIES, start=1):
        bank = "ЗАО «Альфа-Банк»" if i % 2 else "ОАО «Приорбанк»"
        cp = Counterparty(name=name, unp=unp, iban=_iban(i), bank_name=bank, kind=kind)
        cps[kind if kind in {"tax_authority", "own"} else name] = cp
        db.add(cp)
    db.flush()

    romashka, romashka_plus = cps["ООО «Ромашка»"], cps["ООО «Ромашка-Плюс»"]
    techno, alfa, kovalev = cps["ООО «ТехноСфера»"], cps["ЧУП «Альфа Дизайн»"], cps["ИП Ковалёв А.С."]
    office, mns, own_card = cps["ООО «Офис Сервис»"], cps["tax_authority"], cps["own"]

    rules: list = []  # пользовательских правил на старте нет

    def rec(acc, direction, amount, purpose, when, cp=None, cp_name=None, tax_period=None):
        service.record_transaction(db, account=acc, direction=direction, amount_minor=to_minor(amount),
                                   purpose=purpose, booked_at=when, counterparty=cp, counterparty_name=cp_name,
                                   tax_period=tax_period, rules=rules)

    months = _months_before(today, 3)
    for idx, (y, m) in enumerate(months):
        # Выручка от клиентов
        for day, client, base, purpose in [
            (3, techno, 2400, "Оплата по договору №{n} за разработку сайта"),
            (9, alfa, 1350, "Оплата за услуги по акту №{n}"),
            (15, kovalev, 780, "Оплата по счёту №{n} за консультационные услуги"),
            (19, alfa, 950, "Предоплата за дизайн упаковки по договору №{n}"),
            (24, techno, 1900, "Оплата за услуги по договору №{n}, этап {s}"),
        ]:
            amount = round(base * rnd.uniform(0.85, 1.25), 2)
            rec(main, "in", amount, purpose.format(n=100 + idx * 10 + day, s=idx + 1), _at(y, m, day), client)
        # Регулярные расходы
        rec(main, "out", 650, f"Аренда офиса за {month_period(y, m).label}", _at(y, m, 5), office)
        rec(main, "out", round(rnd.uniform(60, 110), 2), "Возмещение коммунальных услуг", _at(y, m, 25), office)
        rec(main, "out", round(rnd.uniform(320, 880), 2), "Оплата за услуги по счёту-фактуре", _at(y, m, 12), romashka)
        rec(main, "out", round(rnd.uniform(9, 18), 2), "Комиссия банка за обслуживание счета", _at(y, m, 28, 9), None, "ЗАО «Альфа-Банк»")
        rec(main, "out", round(rnd.uniform(2, 6), 2), "Комиссия за исходящие платежи", _at(y, m, 28, 10), None, "ЗАО «Альфа-Банк»")

    (y1, m1), (y2, m2), (y3, m3) = months
    # Сложные случаи
    rec(main, "in", 1500, "Пополнение счёта собственными средствами", _at(y1, m1, 2), own_card)
    rec(main, "out", 2000, "Перевод между своими счетами", _at(y1, m1, 20), None, "Накопительный счёт")
    rec(savings, "in", 2000, "Перевод между своими счетами", _at(y1, m1, 20), None, "Текущий счёт ИП")
    rec(main, "out", 450, "Оплата за картриджи по счёту №77", _at(y2, m2, 7), romashka_plus)
    rec(main, "in", 450, "Возврат ошибочно перечисленных средств по счёту №77", _at(y2, m2, 11), romashka_plus)
    rec(main, "in", 600, "Перевод по номеру телефона", _at(y2, m2, 18), None, "Петров И.В.")
    rec(savings, "out", 1000, "Перевод между своими счетами", _at(y3, m3, 4), None, "Текущий счёт ИП")
    rec(main, "in", 1000, "Перевод между своими счетами", _at(y3, m3, 4), None, "Накопительный счёт")
    rec(main, "out", 300, "Возврат предоплаты по договору №131 (отказ от этапа)", _at(y3, m3, 19), techno)
    rec(main, "out", 800, "Перевод на личную карту владельца", _at(y3, m3, 21), own_card)
    rec(main, "in", 350, "Зачисление средств", _at(y3, m3, 26), None, "ООО «Неизвестная компания»")
    rec(main, "out", 210, "Оплата по счёту №5", _at(y3, m3, 27), romashka)

    # Налог за первые два месяца уплачен (рассчитываем тем же кодом, что и в приложении)
    entries = service.ledger_entries(db)
    for (y, m), (py, pm) in [((y2, m2), (y1, m1)), ((y3, m3), (y2, m2))]:
        period = month_period(py, pm)
        s = tax_service.compute_tax(entries, period, TAX_CONFIG, today)
        if s.tax_minor > 0:
            service.record_transaction(
                db, account=main, direction="out", amount_minor=s.tax_minor,
                purpose=f"Налог при УСН за {period.label}", booked_at=_at(y, m, 20, 16), counterparty=mns,
                tax_period=period.key, rules=rules,
            )

    audit.log(db, actor="system", action="seed.loaded",
              summary=f"Загружены демо-данные: остаток основного счёта {fmt_byn(main.balance_minor)}",
              details={"months": [f"{y}-{m:02d}" for y, m in months]})
    db.commit()
