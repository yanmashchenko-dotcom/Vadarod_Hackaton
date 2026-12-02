"""Загрузка демо-данных из банковского архива `backend/data/bank_demo.zip`.

В коде больше нет клиентов, счетов и операций: это данные банка, а не приложения.
Архив — синтетический набор из материалов хакатона; при интеграции его заменяет
BankDataProvider (REST/JSON или шина банка).
"""
import json
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, clock
from .config import get_settings
from .models import Account, Client, Counterparty, Document, Invoice, PlannedOutflow, Transaction
from .services import payroll, supplier_risk
from .services.money import fmt_byn

ARCHIVE = Path(__file__).resolve().parents[1] / "data" / "bank_demo.zip"


def _read_archive() -> dict[str, list[dict]]:
    configured_path = get_settings().bank_zip_path.strip()
    path = Path(configured_path) if configured_path else ARCHIVE
    with ZipFile(path) as archive:
        tables = {}
        for name in ("clients", "accounts", "counterparties", "documents", "transactions", "invoices", "planned_outflows"):
            rows = json.loads(archive.read(f"{name}.json"))
            if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
                raise ValueError(f"{name}.json должен содержать массив записей")
            tables[name] = rows
    return tables


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def seed(db: Session) -> None:
    if db.scalar(select(Account.id).limit(1)) is not None:
        payroll.seed_employees(db)
        supplier_risk.seed_suppliers(db)
        db.commit()
        return

    tables = _read_archive()

    for row in tables["clients"]:
        db.add(Client(id=row["id"], name=row["name"], unp=row["unp"], phone=row.get("phone", ""),
                      kind=row.get("kind", "ip"), accounts=list(row.get("accounts", []))))

    for row in tables["accounts"]:
        db.add(Account(id=row["id"], number=row["number"], title=row.get("title", "Счёт"),
                       currency=row.get("currency", "BYN"), balance_minor=int(row.get("balance_minor", 0)),
                       is_primary=bool(row.get("is_primary"))))

    for row in tables["counterparties"]:
        db.add(Counterparty(id=row["id"], name=row["name"], unp=row["unp"], iban=row["iban"],
                            bank_name=row["bank_name"], kind=row["kind"]))

    for row in tables["documents"]:
        created = _dt(row.get("created_at")) or clock.now()
        db.add(Document(id=row["id"], client_id=row["client_id"], doc_type=row.get("doc_type", "PAYDOCBY"),
                        status=row.get("status", "Черновик"), number=row.get("number", str(row["id"])),
                        attributes=row.get("attributes", {}), payment_id=row.get("payment_id"),
                        created_at=created, updated_at=_dt(row.get("updated_at")) or created))

    for row in tables["transactions"]:
        db.add(Transaction(
            id=row["id"], account_id=row["account_id"], booked_at=_dt(row["booked_at"]),
            direction=row["direction"], amount_minor=row["amount_minor"],
            counterparty_id=row.get("counterparty_id"), counterparty_name=row.get("counterparty_name", ""),
            purpose=row.get("purpose", ""), category=row.get("category"),
            category_source=row.get("category_source", "none"), category_reason=row.get("category_reason", ""),
            category_confidence=float(row.get("category_confidence", 0.0)),
            needs_review=bool(row.get("needs_review")), tax_period=row.get("tax_period"),
            payment_id=row.get("payment_id"), invoice_id=row.get("invoice_id"),
        ))

    for row in tables["invoices"]:
        db.add(Invoice(id=row["id"], number=row["number"], received_at=_dt(row["received_at"]),
                       counterparty_id=row["counterparty_id"], amount_minor=row["amount_minor"],
                       purpose=row["purpose"]))

    for row in tables["planned_outflows"]:
        db.add(PlannedOutflow(id=row["id"], title=row["title"], amount_minor=row["amount_minor"],
                              due_date=_dt(row["due_date"]), source=row.get("source", "history")))

    payroll.seed_employees(db)
    supplier_risk.seed_suppliers(db)
    main = db.scalar(select(Account).where(Account.is_primary.is_(True)))
    client_id = get_settings().owner_client_id
    audit.log(db, actor="system", action="seed.loaded",
              summary=f"Загружены синтетические данные банка: клиент {client_id}, остаток "
                      f"{fmt_byn(main.balance_minor) if main else '—'}",
              details={"active_client_id": client_id, "source": "bank_demo.zip",
                       "documents": len(tables["documents"])})
    db.commit()
