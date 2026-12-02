"""Демосотрудники и суммы зарплат для RISK."""
import re
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Counterparty, Payment, Transaction
from .money import to_minor

SALARY_PURPOSE = "Заработная плата"
BATCH_PURPOSE = "Пакет зарплат"
AMOUNT = r"(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:[.,]\d{1,2})?"
CURRENCY = r"(?:byn|бун|рублей|рубля|рубль|руб\.?)"
SALARY = r"(?:зарплату|зарплата|заработную плату|зп)"
VERB = r"(?:переведи|перешли|отправь|скинь|выплати|заплати|оплати)"


@dataclass(frozen=True)
class Employee:
    name: str
    aliases: tuple[str, ...]
    salary: int
    iban: str


EMPLOYEES = tuple(
    Employee(name, aliases, salary, f"BY00RISK0000000000000000{index:04d}")
    for index, name, aliases, salary in (
        (1, "Анастасия Синяк", ("настя", "насте", "анастасия", "анастасии", "анастасии синяк", "насте синяк"), 1600),
        (2, "Алексей Белов", ("алексей", "алексею", "лёша", "лёше", "алексею белову"), 1450),
        (3, "Александр Пистолетов", ("александр", "александру", "пистолетов", "пистолетову",
                                    "александру пистолетову"), 1250),
        (4, "Иван Соколов", ("иван", "ивану", "ваня", "ване", "ивану соколову"), 1100),
        (5, "Александр Овечкин", ("александр", "александру", "овечкин", "овечкину",
                                 "александру овечкину"), 1350),
        (8, "Алишер Тагирович", ("алишер", "алишера", "алишеру", "алишеру тагировичу"), 1500),
    )
)


def seed_employees(db: Session) -> None:
    numbers = {employee.iban for employee in EMPLOYEES}
    existing = {recipient.iban: recipient for recipient in db.scalars(
        select(Counterparty).where(Counterparty.iban.in_(numbers))
    )}
    for employee in EMPLOYEES:
        recipient = existing.get(employee.iban)
        if recipient is None:
            db.add(Counterparty(name=employee.name, iban=employee.iban, unp="000000000",
                                bank_name="Демобанк RISK", kind="employee"))
        elif recipient.kind == "employee":
            recipient.name = employee.name


def salary_batch_command(text: str) -> re.Match[str] | None:
    command = text.strip().casefold()
    if not command.endswith("?"):
        command = re.sub(rf"^перевели(?=\s+{SALARY}\s+всем\b)", "переведи", command)
    return re.fullmatch(
        rf"{VERB}\s+(?:(?P<salary_before>{SALARY})\s+)?всем(?:\s+(?P<salary_after>{SALARY}))?"
        r"(?:\s*,?\s*кроме\s+(?P<exclusions>.+))?",
        command.rstrip(".!?"),
    )


def salary_command(text: str) -> tuple[str, int | None] | None:
    text = text.strip().casefold().rstrip(".!")
    person = r"(?P<person>[а-яё -]+?)"
    amount = rf"(?P<amount>{AMOUNT})(?:\s*{CURRENCY})?"
    for command in (
        rf"{VERB}\s+{SALARY}\s+{person}(?:\s+{amount})?",
        rf"{VERB}\s+{person}\s+{SALARY}(?:\s+{amount})?",
    ):
        match = re.fullmatch(command, text)
        if match:
            return match["person"].strip(), parse_amount(match["amount"]) if match["amount"] else None
    note = r'(?:\s+с\s+(?:подписью|назначением)\s*:?\s*["«]?(?P<note>зарплата|заработная плата|зп)["»]?)?'
    for command in (
        rf"{VERB}\s+{amount}\s+{person}{note}",
        rf"{VERB}\s+{person}\s+{amount}{note}",
    ):
        match = re.fullmatch(command, text)
        if match:
            name = match["person"].strip()
            if match["note"] or employees_by_name(name):
                return name, parse_amount(match["amount"])
    return None


def parse_amount(text: str) -> int:
    return to_minor(re.sub(r"\s+", "", text).replace(",", "."))


def employees_by_name(name: str) -> list[Employee]:
    key = " ".join(name.casefold().split()).replace("ё", "е")
    return [
        employee for employee in EMPLOYEES
        if key in {value.replace("ё", "е") for value in (employee.name.casefold(), *employee.aliases)}
    ]


def counterparty(db: Session, employee: Employee) -> Counterparty | None:
    return db.scalar(select(Counterparty).where(Counterparty.iban == employee.iban, Counterparty.kind == "employee"))


def usual_salary(db: Session, employee: Employee, counterparty_id: int) -> tuple[int, bool]:
    payments = db.scalars(select(Payment).where(
        Payment.counterparty_id == counterparty_id, Payment.status == "executed",
        Payment.purpose == SALARY_PURPOSE,
    ).order_by(Payment.decided_at.desc(), Payment.id.desc()))
    for payment in payments:
        if not (payment.decision_context or {}).get("deferred_amount"):
            return payment.amount_minor, True
    return employee.salary * 100, False


def monthly_salary_status(db: Session, today: date) -> dict[int, bool]:
    """True для полной выплаты, False для частичной, ключ отсутствует до оплаты."""
    start = datetime(today.year, today.month, 1)
    end = datetime(today.year + (today.month == 12), today.month % 12 + 1, 1)
    status: dict[int, bool] = {}
    payments = db.scalars(select(Payment).where(
        Payment.status == "executed", Payment.purpose == SALARY_PURPOSE,
        Payment.decided_at >= start, Payment.decided_at < end,
    ))
    for payment in payments:
        is_full = not (payment.decision_context or {}).get("deferred_amount")
        status[payment.counterparty_id] = status.get(payment.counterparty_id, False) or is_full
    batch_recipients = db.scalars(select(Transaction.counterparty_id).join(
        Payment, Transaction.payment_id == Payment.id,
    ).where(
        Payment.status == "executed", Payment.purpose == BATCH_PURPOSE,
        Payment.decided_at >= start, Payment.decided_at < end,
    ))
    status.update({recipient_id: True for recipient_id in batch_recipients if recipient_id is not None})
    return status


@dataclass(frozen=True)
class PendingSalary:
    counterparty_id: int
    name: str
    usual: int
    requested: int

    def choose(self, text: str) -> int | None:
        reply = " ".join(text.casefold().rstrip(".!").split())
        if reply in {"обычную", "обычная", "обычно", "как обычно", "верни обычную"}:
            return self.usual
        if reply in {"оставь", "оставь указанную", "указанную", "новую"}:
            return self.requested
        match = re.fullmatch(rf"(?:(?:оставь|поставь|укажи|выбери|выбираю|бери|{VERB})\s+)?({AMOUNT})(?:\s*{CURRENCY})?", reply)
        return parse_amount(match[1]) if match else None
