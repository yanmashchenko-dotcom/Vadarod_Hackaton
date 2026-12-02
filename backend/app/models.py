"""ORM-модели. Деньги хранятся в копейках (int), чтобы не было ошибок округления."""
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class Client(Base):
    """Синтетический профиль клиента из предоставленных организаторами данных."""

    __tablename__ = "clients"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    unp: Mapped[str] = mapped_column(String(9))
    phone: Mapped[str] = mapped_column(String(20), default="")
    kind: Mapped[str] = mapped_column(String(10), default="ip")
    accounts: Mapped[list[str]] = mapped_column(JSON, default=list)


class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str] = mapped_column(String(34), unique=True)
    title: Mapped[str] = mapped_column(String(120))
    currency: Mapped[str] = mapped_column(String(3), default="BYN")
    balance_minor: Mapped[int] = mapped_column(Integer, default=0)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)


class Counterparty(Base):
    __tablename__ = "counterparties"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    unp: Mapped[str] = mapped_column(String(9))  # УНП
    iban: Mapped[str] = mapped_column(String(34))
    bank_name: Mapped[str] = mapped_column(String(120))
    # client | supplier | tax_authority | own | individual
    kind: Mapped[str] = mapped_column(String(20))


class Transaction(Base):
    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    booked_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    direction: Mapped[str] = mapped_column(String(3))  # in | out
    amount_minor: Mapped[int] = mapped_column(Integer)  # всегда > 0
    counterparty_id: Mapped[int | None] = mapped_column(ForeignKey("counterparties.id"), nullable=True)
    counterparty_name: Mapped[str] = mapped_column(String(200))
    purpose: Mapped[str] = mapped_column(Text)

    category: Mapped[str | None] = mapped_column(String(40), nullable=True)
    category_source: Mapped[str] = mapped_column(String(20), default="none")  # rule|user_rule|user|llm|none
    category_reason: Mapped[str] = mapped_column(Text, default="")
    category_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False)
    tax_period: Mapped[str | None] = mapped_column(String(7), nullable=True)  # YYYY-MM, для уплаты налога
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id"), nullable=True)
    invoice_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    counterparty: Mapped[Counterparty | None] = relationship()


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    counterparty_id: Mapped[int] = mapped_column(ForeignKey("counterparties.id"))
    amount_minor: Mapped[int] = mapped_column(Integer)
    purpose: Mapped[str] = mapped_column(Text)
    tax_period: Mapped[str | None] = mapped_column(String(7), nullable=True)
    # draft | awaiting_otp | pending_confirmation | executed | cancelled | failed
    status: Mapped[str] = mapped_column(String(24), default="draft")
    document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id"), nullable=True)
    destination_account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"), nullable=True)
    reserve_transaction_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    decision_context: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    invoice_ids: Mapped[list[int] | None] = mapped_column(JSON, nullable=True)
    confirm_token: Mapped[str] = mapped_column(String(64))
    initiated_by: Mapped[str] = mapped_column(String(20), default="agent")
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    counterparty: Mapped[Counterparty] = relationship()


class Invoice(Base):
    """Неоплаченный входящий счёт из синтетического набора RISK."""

    __tablename__ = "invoices"

    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str] = mapped_column(String(40), unique=True)
    received_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    counterparty_id: Mapped[int] = mapped_column(ForeignKey("counterparties.id"))
    amount_minor: Mapped[int] = mapped_column(Integer)
    purpose: Mapped[str] = mapped_column(Text)
    counterparty: Mapped[Counterparty] = relationship()


class Document(Base):
    """Платёжный документ по спецификации Хакатона: Черновик → Принят банком → Исполнен/Отклонен."""

    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(Integer, index=True)
    doc_type: Mapped[str] = mapped_column(String(20), default="PAYDOCBY")
    status: Mapped[str] = mapped_column(String(20), default="Черновик")
    number: Mapped[str] = mapped_column(String(40))
    attributes: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    # Без FK: payments.document_id уже ссылается сюда, двойная связь мешает SQLite.
    payment_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime)


class OtpChallenge(Base):
    """Одноразовый код. Хранится только хешем; в API и в журнал код не попадает."""

    __tablename__ = "otp_challenges"

    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id"), nullable=True)
    document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id"), nullable=True)
    salt: Mapped[str] = mapped_column(String(32))
    code_hash: Mapped[str] = mapped_column(String(64))
    channel_info: Mapped[list[dict]] = mapped_column(JSON, default=list)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=5)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    conversation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class IdempotencyRecord(Base):
    """Защита от повторной отправки одного и того же документа/платежа."""

    __tablename__ = "idempotency_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    scope: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime)


class PlannedOutflow(Base):
    """Плановое списание для финансового прогноза (например, регулярная аренда)."""

    __tablename__ = "planned_outflows"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    amount_minor: Mapped[int] = mapped_column(Integer)
    due_date: Mapped[datetime] = mapped_column(DateTime)
    source: Mapped[str] = mapped_column(String(40), default="history")


class ClassificationRule(Base):
    """Правило, которое пользователь задал сам (ответ на вопрос агента или ручная правка)."""

    __tablename__ = "classification_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    match_type: Mapped[str] = mapped_column(String(20))  # counterparty | keyword
    value: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime)


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, index=True)
    actor: Mapped[str] = mapped_column(String(20))  # user | agent | system
    action: Mapped[str] = mapped_column(String(60))
    entity: Mapped[str | None] = mapped_column(String(40), nullable=True)
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    conversation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
