"""Демо-данные: синтетические профили из материалов хакатона + история для налогов.

Основные счета/контрагенты/документы взяты из папки `Хакатон/` (все значения
синтетические, предоставлены организаторами). Дополнительно генерируется
детерминированная история за 3 месяца для классификации и налогов (seed=42).
"""
import random
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, clock
from .mock_bank import service
from .models import Account, Client, Counterparty, Document, Invoice, PlannedOutflow
from .seed_hackathon import CLIENTS, COUNTERPARTIES, DOCUMENTS
from .services import payroll
from .services import tax as tax_service
from .services.money import fmt_byn, to_minor
from .services.periods import month_period
from .services.tax_config import TAX_CONFIG

# Дополнительные контрагенты для классификации и проверки неоднозначности.
EXTRA_COUNTERPARTIES = [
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


def _doc_date(value: str, fallback: date) -> datetime:
    try:
        return datetime.strptime(value, "%d.%m.%Y")
    except (TypeError, ValueError):
        return datetime.combine(fallback, time(12))


def _seed_tax_reserve(db: Session) -> None:
    db.add(Account(number=service.TAX_RESERVE_NUMBER, title="Налоговая копилка", balance_minor=0))
    db.add(Counterparty(name="Налоговая копилка", unp="000000000", iban=service.TAX_RESERVE_NUMBER,
                        bank_name=service.RISK_INTERNAL_BANK, kind="own"))


def _seed_risk_scenarios(db: Session) -> None:
    today = clock.today()
    if db.scalar(select(Invoice.id).limit(1)) is None:
        vector = Counterparty(name="ООО «Вектор»", unp="199003001", iban=_iban(15),
                             bank_name=service.RISK_INTERNAL_BANK, kind="supplier")
        db.add(vector)
        db.flush()
        for i, (name, amount, purpose) in enumerate((
            ("ООО «Ромашка»", 1200, "Оплата услуг по входящему счёту RISK-001"),
            ("ООО «Офис Сервис»", 650, "Оплата аренды по входящему счёту RISK-002"),
            ("ООО «Вектор»", 300, "Оплата поставки по входящему счёту RISK-003"),
        ), start=1):
            cp = db.scalar(select(Counterparty).where(Counterparty.name == name))
            if cp:
                db.add(Invoice(number=f"RISK-{i:03d}", counterparty_id=cp.id, amount_minor=to_minor(amount),
                               purpose=purpose, received_at=datetime.combine(today - timedelta(days=i), time(12))))
    for title, amount, days in (("Зарплата сотрудникам", 2800, 10), ("Расчёт с партнёрами", 1200, 18)):
        if db.scalar(select(PlannedOutflow.id).where(PlannedOutflow.title == title)) is None:
            db.add(PlannedOutflow(title=title, amount_minor=to_minor(amount), source="demo_schedule",
                                  due_date=datetime.combine(today + timedelta(days=days), time(10))))


def seed(db: Session) -> None:
    if db.scalar(select(Account.id).limit(1)) is not None:
        if db.scalar(select(Account.id).where(Account.number == service.TAX_RESERVE_NUMBER)) is None:
            _seed_tax_reserve(db)
        _seed_risk_scenarios(db)
        payroll.seed_employees(db)
        db.commit()
        return
    rnd = random.Random(42)
    today = clock.today()

    for cid, name, unp, phone, accounts in CLIENTS:
        db.add(Client(id=cid, name=name, unp=unp, phone=phone,
                      kind="ip" if "Индивидуальный" in name else "legal", accounts=accounts))

    main = Account(number="BY02BPSB30121962750139330010", title="Текущий счёт ИП", balance_minor=to_minor(24950),
                   is_primary=True)
    savings = Account(number="BY03BPSB30121692710539330020", title="Накопительный счёт", balance_minor=to_minor(19830))
    db.add_all([main, savings])

    cps: dict[str, Counterparty] = {}
    for i, (name, unp, kind) in enumerate(EXTRA_COUNTERPARTIES, start=1):
        bank = "ЗАО «Альфа-Банк»" if i % 2 else "ОАО «Приорбанк»"
        cp = Counterparty(name=name, unp=unp, iban=_iban(i), bank_name=bank, kind=kind)
        cps[kind if kind in {"tax_authority", "own"} else name] = cp
        db.add(cp)
    doc_cps: dict[str, Counterparty] = {}
    for code, name, unp, iban, bank in COUNTERPARTIES:
        cp = Counterparty(name=name, unp=unp, iban=iban, bank_name=bank or "ОАО 'СБЕР БАНК' Г.МИНСК",
                          kind="supplier")
        doc_cps.setdefault(name, cp)
        db.add(cp)
    db.flush()

    romashka, romashka_plus = cps["ООО «Ромашка»"], cps["ООО «Ромашка-Плюс»"]
    techno, alfa, kovalev = cps["ООО «ТехноСфера»"], cps["ЧУП «Альфа Дизайн»"], cps["ИП Ковалёв А.С."]
    office, mns, own_card = cps["ООО «Офис Сервис»"], cps["tax_authority"], cps["own"]

    rules: list = []
    rec = lambda acc, direction, amount, purpose, when, cp=None, cp_name=None, tax_period=None: service.record_transaction(
        db, account=acc, direction=direction, amount_minor=to_minor(amount), purpose=purpose, booked_at=when,
        counterparty=cp, counterparty_name=cp_name, tax_period=tax_period, rules=rules,
    )

    months = _months_before(today, 3)
    for idx, (y, m) in enumerate(months):
        for day, client, base, purpose in [
            (3, techno, 2400, "Оплата по договору №{n} за разработку сайта"),
            (9, alfa, 1350, "Оплата за услуги по акту №{n}"),
            (15, kovalev, 780, "Оплата по счёту №{n} за консультационные услуги"),
            (19, alfa, 950, "Предоплата за дизайн упаковки по договору №{n}"),
            (24, techno, 1900, "Оплата за услуги по договору №{n}, этап {s}"),
        ]:
            amount = round(base * rnd.uniform(0.85, 1.25), 2)
            rec(main, "in", amount, purpose.format(n=100 + idx * 10 + day, s=idx + 1), _at(y, m, day), client)
        rec(main, "out", 650, f"Аренда офиса за {month_period(y, m).label}", _at(y, m, 5), office)
        rec(main, "out", round(rnd.uniform(60, 110), 2), "Возмещение коммунальных услуг", _at(y, m, 25), office)
        rec(main, "out", round(rnd.uniform(320, 880), 2), "Оплата за услуги по счёту-фактуре", _at(y, m, 12), romashka)
        rec(main, "out", round(rnd.uniform(9, 18), 2), "Комиссия банка за обслуживание счета", _at(y, m, 28, 9), None,
            "ЗАО «Альфа-Банк»")
        rec(main, "out", round(rnd.uniform(2, 6), 2), "Комиссия за исходящие платежи", _at(y, m, 28, 10), None,
            "ЗАО «Альфа-Банк»")

    (y1, m1), (y2, m2), (y3, m3) = months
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

    # Документы из материалов хакатона. История активного клиента — ещё и операции в ленте.
    for client_id, doc_id, attrs in DOCUMENTS:
        when = _doc_date(attrs.get("COMMON_COLUMNS_DOC_DATE"), today)
        db.add(Document(
            id=doc_id, client_id=client_id, doc_type="PAYDOCBY", status="Исполнен",
            number=attrs.get("COMMON_COLUMNS_DOC_NUMBER") or str(doc_id), attributes=attrs,
            created_at=when, updated_at=when,
        ))
        if client_id == 2000000020:
            cp = doc_cps.get(attrs.get("COMMON_COLUMNS_CONTRAGENT", ""))
            amount = attrs.get("COMMON_COLUMNS_AMOUNT", "0").replace(",", ".")
            try:
                minor = to_minor(amount)
            except Exception:
                minor = 0
            if cp and minor > 0:
                rec(main, "out", float(minor) / 100, attrs.get("PAYMENT_PURPOSE", "Оплата по документу"), when, cp)

    db.add_all([
        PlannedOutflow(title="ООО Альфа — регулярные закупки", amount_minor=to_minor(1045.25),
                       due_date=datetime.combine(today + timedelta(days=12), time(10)), source="history"),
        PlannedOutflow(title="ООО Бета — услуги", amount_minor=to_minor(2675.00),
                       due_date=datetime.combine(today + timedelta(days=21), time(10)), source="history"),
        PlannedOutflow(title="Аренда офиса", amount_minor=to_minor(650.00),
                       due_date=datetime.combine(today + timedelta(days=5), time(10)), source="history"),
    ])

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

    # История выше нужна для классификации и налогов; стартовый остаток зафиксирован
    # на значении из материалов хакатона, чтобы демо совпадало со спецификацией API.
    main.balance_minor = to_minor(24950)
    savings.balance_minor = to_minor(19830)

    _seed_tax_reserve(db)
    _seed_risk_scenarios(db)
    payroll.seed_employees(db)
    audit.log(db, actor="system", action="seed.loaded",
              summary=f"Загружены синтетические данные хакатона: клиент 2000000020, остаток {fmt_byn(main.balance_minor)}",
              details={"active_client_id": 2000000020, "documents": len(DOCUMENTS)})
    db.commit()
