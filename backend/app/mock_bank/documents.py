"""Spec-совместимый слой документов из папки `Хакатон/` (/api/v1/...).

JWT и X-Request-ID имитируются (демо-токен `Bearer demo`), X-Idempotency-Key
проверяется по-настоящему. Деньги списываются только через sign с OTP.
"""
import secrets
from datetime import date

from fastapi import APIRouter, Depends, Header
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import audit, clock
from ..db import get_db
from ..errors import InvalidState, NotFound, Unauthorized, ValidationFailed
from ..models import Account, Client, Counterparty, Document, IdempotencyRecord, Invoice, Transaction
from ..schemas import (
    DocumentCreateIn,
    DocumentOut,
    DocumentPatchIn,
    DocumentSignIn,
    OtpSentOut,
)
from ..services.money import to_minor
from . import service

router = APIRouter(prefix="/api/v1", tags=["spec-api"])
AMOUNT_KEY = "COMMON_COLUMNS_AMOUNT"
PURPOSE_KEY = "PAYMENT_PURPOSE"
NAME_KEY = "COMMON_COLUMNS_CONTRAGENT"


def require_demo_jwt(authorization: str | None = Header(default=None)) -> str:
    """Имитация JWT: в демо достаточно заголовка `Authorization: Bearer demo`."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise Unauthorized("Нужен заголовок Authorization: Bearer <демо-токен>")
    return authorization[7:].strip()


def consume_idempotency(db: Session, key: str, scope: str) -> None:
    if len(key) < 8:
        raise ValidationFailed("X-Idempotency-Key слишком короткий", key=key)
    exists = db.scalar(select(IdempotencyRecord.id).where(IdempotencyRecord.key == key))
    if exists is not None:
        raise InvalidState("Запрос с таким X-Idempotency-Key уже выполнен", idempotency_key=key)
    db.add(IdempotencyRecord(key=key, scope=scope, created_at=clock.now()))
    db.flush()


def doc_out(doc: Document) -> DocumentOut:
    return DocumentOut(
        id=doc.id, client_id=doc.client_id, docType=doc.doc_type, status=doc.status, number=doc.number,
        attributes=dict(doc.attributes), payment_id=doc.payment_id, created_at=doc.created_at,
        updated_at=doc.updated_at,
    )


def get_document(db: Session, client_id: int, doc_id: int) -> Document:
    doc = db.get(Document, doc_id)
    if doc is None or doc.client_id != client_id:
        raise NotFound(f"Документ #{doc_id} не найден у клиента {client_id}", document_id=doc_id)
    return doc


def list_documents(db: Session, client_id: int) -> list[Document]:
    return list(db.scalars(
        select(Document).where(Document.client_id == client_id).order_by(Document.id)
    ))


def create_document(db: Session, client_id: int, attrs: dict[str, str], idem_key: str, *, commit: bool = True) -> Document:
    consume_idempotency(db, idem_key, f"document.create:{client_id}")
    count = db.scalar(select(func.count()).select_from(Document).where(Document.client_id == client_id)) or 0
    doc = Document(
        client_id=client_id,
        doc_type="PAYDOCBY",
        status="Черновик",
        number=f"DV-{clock.today().year}-{count + 1001:05d}",
        attributes=dict(attrs),
        created_at=clock.now(),
        updated_at=clock.now(),
    )
    db.add(doc)
    db.flush()
    audit.log(db, actor="agent", action="document.created", entity="document", entity_id=doc.id,
              summary=f"Создан черновик документа #{doc.id} ({doc.number})", details={"client_id": client_id})
    if commit:
        db.commit()
    return doc


def _amount_from_attrs(attrs: dict[str, str]) -> int:
    raw = attrs.get(AMOUNT_KEY)
    if not raw:
        raise ValidationFailed("В реквизитах отсутствует сумма (COMMON_COLUMNS_AMOUNT)", attributes=attrs)
    try:
        value = to_minor(str(raw).replace(",", "."))
    except Exception as e:
        raise ValidationFailed("Некорректная сумма документа", amount=raw) from e
    if value <= 0:
        raise ValidationFailed("Сумма документа должна быть больше нуля", amount=raw)
    return value


def _counterparty(db: Session, attrs: dict[str, str]) -> Counterparty:
    name = attrs.get(NAME_KEY, "").strip()
    cp = None
    if name:
        cp = db.scalar(select(Counterparty).where(Counterparty.name == name).limit(1))
    if cp is None or cp.bank_name == service.RISK_INTERNAL_BANK:
        raise ValidationFailed("Получатель не найден в справочнике внешних контрагентов", counterparty=name)
    return cp


def fill_document(db: Session, client_id: int, doc_id: int, patch: dict[str, str], idem_key: str) -> Document:
    consume_idempotency(db, idem_key, f"document.fill:{doc_id}")
    doc = get_document(db, client_id, doc_id)
    if doc.status != "Черновик":
        raise InvalidState(f"Документ #{doc.id} уже в статусе «{doc.status}» — правка невозможна", status=doc.status)
    attrs = {**doc.attributes, **patch}
    amount_minor = _amount_from_attrs(attrs)
    purpose = attrs.get(PURPOSE_KEY, "").strip()
    if len(purpose) < 3:
        raise ValidationFailed("Укажите назначение платежа (PAYMENT_PURPOSE)", attributes=patch)
    cp = _counterparty(db, attrs)
    attrs[NAME_KEY] = cp.name
    doc.attributes = attrs
    doc.updated_at = clock.now()
    if doc.payment_id is None:
        payment = service.create_payment(
            db, counterparty_id=cp.id, amount_minor=amount_minor, purpose=purpose,
            account_id=None, initiated_by="agent", document_id=doc.id, commit=False,
        )
        doc.payment_id = payment.id
    else:
        payment = service.get_payment(db, doc.payment_id)
        if payment.status != "draft":
            raise InvalidState("Платёж уже отправлен — реквизиты изменить нельзя", status=payment.status)
        payment.counterparty_id = cp.id
        payment.counterparty = cp
        payment.amount_minor = amount_minor
        payment.purpose = purpose
        payment.confirm_token = secrets.token_urlsafe(24)
        old_context = payment.decision_context or {}
        account = service.get_account(db, payment.account_id)
        payment.decision_context = {
            "request": old_context.get("request", ""), "steps": old_context.get("steps", []),
            "risk": service.payment_risk(db, account, amount_minor) if cp.kind != "tax_authority" else None,
        }
    db.flush()
    audit.log(db, actor="agent", action="document.filled", entity="document", entity_id=doc.id,
              summary=f"Реквизиты документа #{doc.id} заполнены: {cp.name}, {amount_minor / 100:.2f} BYN",
              details={"counterparty": cp.name, "amount": str(amount_minor / 100), "purpose": purpose})
    db.commit()
    return doc


def send_document_code(db: Session, client_id: int, doc_id: int, conversation_id: str | None = None) -> OtpSentOut:
    doc = get_document(db, client_id, doc_id)
    if doc.status != "Черновик" or doc.payment_id is None:
        raise InvalidState("Документ не готов к отправке: заполните реквизиты", status=doc.status)
    info = service.send_payment_code(db, doc.payment_id, conversation_id)
    return OtpSentOut(**info)


def sign_document(db: Session, client_id: int, doc_id: int, code: str, idem_key: str,
                  conversation_id: str | None = None) -> Document:
    consume_idempotency(db, idem_key, f"document.sign:{doc_id}")
    doc = get_document(db, client_id, doc_id)
    if doc.status != "Черновик" or doc.payment_id is None:
        raise InvalidState("Документ не готов к подписанию", status=doc.status)
    payment = service.get_payment(db, doc.payment_id)
    service.confirm_payment(db, payment.id, payment.confirm_token, code, conversation_id)
    doc.status = "Исполнен"
    doc.updated_at = clock.now()
    db.flush()
    audit.log(db, actor="user", action="document.signed", entity="document", entity_id=doc.id,
              summary=f"Документ #{doc.id} подписан OTP и исполнен", details={"signType": "OTP_SMS"})
    db.commit()
    return doc


# ---------- HTTP ----------


@router.get("/accounts/{account_number}/balance", summary="Остаток счёта (спецификация банка)")
def spec_balance(account_number: str, db: Session = Depends(get_db), _: str = Depends(require_demo_jwt)) -> dict:
    account = db.scalar(select(Account).where(Account.number == account_number).limit(1))
    if account is None:
        raise NotFound(f"Счёт {account_number} не найден", accountNumber=account_number)
    client_id = next(
        (c.id for c in db.scalars(select(Client)) if account_number in (c.accounts or [])),
        2000000020,
    )
    balance, currency = account.balance_minor / 100, account.currency
    return {
        "accountNumber": account_number,
        "clientId": client_id,
        "currency": {"code": "933", "alphaCode": currency},
        "balance": f"{balance:.2f}",
    }


@router.get("/clients/{client_id}", summary="Профиль клиента (спецификация банка)")
def spec_client(client_id: int, db: Session = Depends(get_db), _: str = Depends(require_demo_jwt)) -> dict:
    c = db.get(Client, client_id)
    if c is None:
        raise NotFound(f"Клиент {client_id} не найден", clientId=client_id)
    return {
        "id": c.id, "name": c.name, "unp": c.unp, "type": {"nameShort": c.kind.upper()},
        "contacts": {"chiefPhone": c.phone}, "accounts": list(c.accounts),
    }


@router.get("/clients/{client_id}/counterparties", summary="Контрагенты клиента (спецификация банка)")
def spec_counterparties(client_id: int, unp: str | None = None, name: str | None = None,
                        db: Session = Depends(get_db), _: str = Depends(require_demo_jwt)) -> list[dict]:
    # Справочник клиента собираем из его исполненных документов: отдельной
    # связи «клиент — контрагент» в банковской выписке нет.
    names = {
        doc.attributes.get(NAME_KEY)
        for doc in list_documents(db, client_id)
        if doc.attributes.get(NAME_KEY)
    }
    rows = []
    for cp in db.scalars(select(Counterparty).where(Counterparty.name.in_(names)).order_by(Counterparty.name)):
        if unp and cp.unp != unp:
            continue
        if name and name.lower() not in cp.name.lower():
            continue
        rows.append({"counterparty_id": f"CP-{cp.id:03d}", "name": cp.name, "unp": cp.unp,
                     "account": cp.iban, "bankName": cp.bank_name})
    return rows


@router.get("/accounts/{account_number}/transactions", summary="Операции по счёту (спецификация банка)")
def spec_transactions(account_number: str, limit: int = 50, date_from: date | None = None,
                      date_to: date | None = None, db: Session = Depends(get_db),
                      _: str = Depends(require_demo_jwt)) -> list[dict]:
    account = db.scalar(select(Account).where(Account.number == account_number).limit(1))
    if account is None:
        raise NotFound(f"Счёт {account_number} не найден", accountNumber=account_number)
    rows, _total = service.list_transactions(
        db, limit=min(max(limit, 1), 200), date_from=date_from, date_to=date_to,
        account_id=account.id,
    )
    return [{
        "id": tx.id, "account_id": tx.account_id, "booked_at": tx.booked_at.isoformat(),
        "direction": tx.direction, "amount": f"{tx.amount_minor / 100:.2f}",
        "counterparty_id": tx.counterparty_id, "counterparty_name": tx.counterparty_name,
        "purpose": tx.purpose, "category": tx.category, "needs_review": tx.needs_review,
        "tax_period": tx.tax_period, "payment_id": tx.payment_id,
    } for tx in rows]


@router.get("/clients/{client_id}/invoices", summary="Счета на оплату клиента (спецификация банка)")
def spec_invoices(client_id: int, db: Session = Depends(get_db),
                  _: str = Depends(require_demo_jwt)) -> list[dict]:
    paid = select(Transaction.invoice_id).where(Transaction.invoice_id.is_not(None))
    rows = db.scalars(select(Invoice).where(Invoice.id.not_in(paid)).order_by(Invoice.received_at))
    return [{
        "id": inv.id, "client_id": client_id, "number": inv.number,
        "date": inv.received_at.date().isoformat(), "due_date": None,
        "amount": f"{inv.amount_minor / 100:.2f}",
        "counterparty_name": inv.counterparty.name if inv.counterparty else "",
        "status": "open",
    } for inv in rows]


@router.get("/clients/{client_id}/contracts", summary="Договоры клиента (спецификация банка)")
def spec_contracts(client_id: int, _: str = Depends(require_demo_jwt)) -> list[dict]:
    # В демо-наборе нет отдельного реестра договоров: реквизиты берутся из документов.
    return []


@router.get("/clients/{client_id}/documents", response_model=list[DocumentOut], summary="Документы клиента")
def spec_list_documents(client_id: int, status: str | None = None, date_from: date | None = None,
                        db: Session = Depends(get_db), _: str = Depends(require_demo_jwt)) -> list[DocumentOut]:
    docs = list_documents(db, client_id)
    if status:
        docs = [d for d in docs if d.status == status]
    if date_from:
        docs = [d for d in docs if d.created_at.date() >= date_from]
    return [doc_out(d) for d in docs]


@router.post("/clients/{client_id}/documents", response_model=DocumentOut, status_code=201,
             summary="Создать черновик документа")
def spec_create_document(client_id: int, body: DocumentCreateIn,
                         x_idempotency_key: str = Header(..., alias="X-Idempotency-Key"),
                         db: Session = Depends(get_db), _: str = Depends(require_demo_jwt)) -> DocumentOut:
    return doc_out(create_document(db, client_id, body.attributes, x_idempotency_key))


@router.get("/clients/{client_id}/documents/{doc_id}", response_model=DocumentOut)
def spec_get_document(client_id: int, doc_id: int, db: Session = Depends(get_db),
                      _: str = Depends(require_demo_jwt)) -> DocumentOut:
    return doc_out(get_document(db, client_id, doc_id))


@router.patch("/clients/{client_id}/documents/{doc_id}", response_model=DocumentOut,
              summary="Заполнить/изменить реквизиты черновика")
def spec_fill_document(client_id: int, doc_id: int, body: DocumentPatchIn,
                       x_idempotency_key: str = Header(..., alias="X-Idempotency-Key"),
                       db: Session = Depends(get_db), _: str = Depends(require_demo_jwt)) -> DocumentOut:
    return doc_out(fill_document(db, client_id, doc_id, body.attributes, x_idempotency_key))


@router.post("/clients/{client_id}/documents/{doc_id}/send-code", response_model=OtpSentOut,
             summary="Отправить код подтверждения (почта/Telegram)")
def spec_send_code(client_id: int, doc_id: int, conversation_id: str | None = None,
                   db: Session = Depends(get_db), _: str = Depends(require_demo_jwt)) -> OtpSentOut:
    return send_document_code(db, client_id, doc_id, conversation_id)


@router.post("/clients/{client_id}/documents/{doc_id}/sign", response_model=DocumentOut,
             summary="Подписать OTP и отправить документ в банк")
def spec_sign_document(client_id: int, doc_id: int, body: DocumentSignIn,
                       x_idempotency_key: str = Header(..., alias="X-Idempotency-Key"),
                       conversation_id: str | None = None, db: Session = Depends(get_db),
                       _: str = Depends(require_demo_jwt)) -> DocumentOut:
    return doc_out(sign_document(db, client_id, doc_id, body.signature, x_idempotency_key, conversation_id))
