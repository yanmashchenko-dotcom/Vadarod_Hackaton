"""ORM-модели. Деньги хранятся в копейках (int), чтобы не было ошибок округления."""
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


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

    counterparty: Mapped[Counterparty | None] = relationship()


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    counterparty_id: Mapped[int] = mapped_column(ForeignKey("counterparties.id"))
    amount_minor: Mapped[int] = mapped_column(Integer)
    purpose: Mapped[str] = mapped_column(Text)
    tax_period: Mapped[str | None] = mapped_column(String(7), nullable=True)
    # pending_confirmation | executed | cancelled | failed
    status: Mapped[str] = mapped_column(String(24), default="pending_confirmation")
    confirm_token: Mapped[str] = mapped_column(String(64))
    initiated_by: Mapped[str] = mapped_column(String(20), default="agent")
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    counterparty: Mapped[Counterparty] = relationship()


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
