"""Бизнес-логика имитации банка: счета, операции, контрагенты, платежи, налоги.

Ключевое правило безопасности: create_payment только создаёт платёж в статусе
pending_confirmation. Деньги списываются исключительно в confirm_payment, который
требует одноразовый токен. Токен отдаётся только UI; у агента нет инструмента
подтверждения и он никогда не видит токен.
"""
import secrets
from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import audit, clock
from ..errors import InsufficientFunds, InvalidState, InvalidToken, NotFound, ValidationFailed
from ..models import Account, ClassificationRule, Counterparty, Payment, Transaction
from ..services import tax as tax_service
from ..services.classification import CATEGORIES, Category, TxFacts, UserRule, classify
from ..services.ledger import LedgerEntry, build_ledger
from ..services.money import fmt_byn, from_minor
from ..services.periods import parse_period
from ..services.tax_config import TAX_CONFIG
from . import search as cp_search

# ---------- Счета ----------


def accounts(db: Session) -> list[Account]:
    return list(db.scalars(select(Account).order_by(Account.is_primary.desc(), Account.id)))


def primary_account(db: Session) -> Account:
    acc = db.scalar(select(Account).where(Account.is_primary.is_(True)))
    if acc is None:
        raise NotFound("Основной счёт не найден")
    return acc


def get_account(db: Session, account_id: int | None) -> Account:
    if account_id is None:
        return primary_account(db)
    acc = db.get(Account, account_id)
    if acc is None:
        raise NotFound(f"Счёт #{account_id} не найден", account_id=account_id)
    return acc


# ---------- Контрагенты ----------


def counterparties(db: Session) -> list[Counterparty]:
    return list(db.scalars(select(Counterparty).order_by(Counterparty.name)))


def get_counterparty(db: Session, cp_id: int) -> Counterparty:
    cp = db.get(Counterparty, cp_id)
    if cp is None:
        raise NotFound(f"Контрагент #{cp_id} не найден", counterparty_id=cp_id)
    return cp


def search_counterparties(db: Session, query: str) -> tuple[cp_search.SearchResult, dict[int, Counterparty]]:
    query = query.strip()
    if len(query) < 2:
        raise ValidationFailed("Запрос для поиска контрагента слишком короткий", query=query)
    all_cps = counterparties(db)
    by_id = {c.id: c for c in all_cps}
    # По УНП — точное совпадение
    if query.isdigit() and len(query) == 9:
        hits = [c for c in all_cps if c.unp == query]
        if hits:
            m = [cp_search.Match(c.id, c.name, 1.0) for c in hits]
            return cp_search.SearchResult(m, True, False, "Найдено по УНП."), by_id
    return cp_search.search(query, [(c.id, c.name) for c in all_cps]), by_id


# ---------- Классификация ----------


def user_rules(db: Session) -> list[UserRule]:
    rules = db.scalars(select(ClassificationRule).order_by(ClassificationRule.id.desc()))
    return [UserRule(r.match_type, r.value, Category(r.category)) for r in rules]


def facts_of(tx: Transaction) -> TxFacts:
    cp = tx.counterparty
    return TxFacts(
        direction=tx.direction,
        purpose=tx.purpose,
        counterparty_id=tx.counterparty_id,
        counterparty_name=tx.counterparty_name,
        counterparty_kind=cp.kind if cp else None,
    )


def apply_classification(tx: Transaction, rules: list[UserRule]) -> None:
    result = classify(facts_of(tx), rules)
    tx.category = result.category.value if result.category else None
    tx.category_source = result.source
    tx.category_reason = result.reason
    tx.category_confidence = result.confidence
    tx.needs_review = result.needs_review


def record_transaction(
    db: Session,
    *,
    account: Account,
    direction: str,
    amount_minor: int,
    purpose: str,
    booked_at: datetime,
    counterparty: Counterparty | None = None,
    counterparty_name: str | None = None,
    tax_period: str | None = None,
    payment_id: int | None = None,
    rules: list[UserRule] | None = None,
) -> Transaction:
    """Проводит операцию: меняет баланс и сразу классифицирует её правилами."""
    tx = Transaction(
        account_id=account.id,
        booked_at=booked_at,
        direction=direction,
        amount_minor=amount_minor,
        counterparty_id=counterparty.id if counterparty else None,
        counterparty_name=counterparty.name if counterparty else (counterparty_name or "Неизвестный отправитель"),
        purpose=purpose,
        tax_period=tax_period,
        payment_id=payment_id,
    )
    tx.counterparty = counterparty
    apply_classification(tx, rules if rules is not None else user_rules(db))
    account.balance_minor += amount_minor if direction == "in" else -amount_minor
    db.add(tx)
    db.flush()
    return tx


def get_transaction(db: Session, tx_id: int) -> Transaction:
    tx = db.get(Transaction, tx_id)
    if tx is None:
        raise NotFound(f"Операция #{tx_id} не найдена", transaction_id=tx_id)
    return tx


def list_transactions(
    db: Session,
    *,
    limit: int = 20,
    offset: int = 0,
    date_from: date | None = None,
    date_to: date | None = None,
    direction: str | None = None,
    category: str | None = None,
    needs_review: bool | None = None,
    counterparty_id: int | None = None,
    account_id: int | None = None,
) -> tuple[list[Transaction], int]:
    stmt = select(Transaction)
    if account_id is not None:
        stmt = stmt.where(Transaction.account_id == account_id)
    if date_from:
        stmt = stmt.where(Transaction.booked_at >= datetime.combine(date_from, datetime.min.time()))
    if date_to:
        stmt = stmt.where(Transaction.booked_at <= datetime.combine(date_to, datetime.max.time()))
    if direction:
        stmt = stmt.where(Transaction.direction == direction)
    if category:
        stmt = stmt.where(Transaction.category == category)
    if needs_review is not None:
        stmt = stmt.where(Transaction.needs_review.is_(needs_review))
    if counterparty_id is not None:
        stmt = stmt.where(Transaction.counterparty_id == counterparty_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Transaction.booked_at.desc(), Transaction.id.desc()).limit(limit).offset(offset))
    return list(rows), total


def set_category(
    db: Session,
    tx_id: int,
    category: Category,
    *,
    actor: str,
    remember: bool = False,
    remember_by: str = "counterparty",
    keyword: str | None = None,
    conversation_id: str | None = None,
) -> tuple[Transaction, bool, list[int]]:
    """Ручная (или по ответу пользователя) смена категории; опционально — запомнить как правило."""
    tx = get_transaction(db, tx_id)
    old = tx.category
    info = CATEGORIES[category]
    tx.category = category.value
    tx.category_source = "user"
    tx.category_reason = f"указано пользователем; {info.base_note}"
    tx.category_confidence = 1.0
    tx.needs_review = False

    rule_created, reclassified = False, []
    if remember:
        if remember_by == "keyword":
            if not keyword or keyword.lower() not in tx.purpose.lower():
                raise ValidationFailed("Ключевое слово должно встречаться в назначении платежа", keyword=keyword)
            rule = ClassificationRule(match_type="keyword", value=keyword, category=category.value, created_at=clock.now())
        else:
            if tx.counterparty_id is None:
                raise ValidationFailed("У операции нет контрагента — запомните правило по ключевому слову")
            rule = ClassificationRule(
                match_type="counterparty", value=str(tx.counterparty_id), category=category.value, created_at=clock.now()
            )
        db.add(rule)
        db.flush()
        rule_created = True
        rules = user_rules(db)
        for other in db.scalars(select(Transaction).where(Transaction.needs_review.is_(True))):
            apply_classification(other, rules)
            if not other.needs_review:
                reclassified.append(other.id)

    audit.log(
        db,
        actor=actor,
        action="transaction.category_changed",
        entity="transaction",
        entity_id=tx.id,
        summary=f"Категория операции #{tx.id}: {old or '—'} → {category.value}"
        + (" (запомнено как правило)" if rule_created else ""),
        details={"from": old, "to": category.value, "rule_created": rule_created, "reclassified": reclassified},
        conversation_id=conversation_id,
    )
    db.commit()
    return tx, rule_created, reclassified


def apply_llm_suggestion(
    db: Session,
    tx_id: int,
    category: Category,
    confidence: float,
    rationale: str,
    threshold: float,
    conversation_id: str | None = None,
) -> tuple[Transaction, bool]:
    """Предложение категории от LLM. Применяется только при высокой уверенности; иначе нужен ответ пользователя."""
    tx = get_transaction(db, tx_id)
    if not tx.needs_review:
        raise InvalidState(
            "Операция уже классифицирована правилами или пользователем — предложение LLM не требуется",
            category=tx.category,
            source=tx.category_source,
        )
    confidence = max(0.0, min(1.0, confidence))
    accepted = confidence >= threshold
    if accepted:
        tx.category = category.value
        tx.category_source = "llm"
        tx.category_reason = f"предложено AI (уверенность {confidence:.0%}): {rationale}; {CATEGORIES[category].base_note}"
        tx.category_confidence = confidence
        tx.needs_review = False
    audit.log(
        db,
        actor="agent",
        action="transaction.category_suggested",
        entity="transaction",
        entity_id=tx.id,
        summary=f"AI предложил категорию {category.value} для операции #{tx.id} "
        f"(уверенность {confidence:.0%}) — {'применено' if accepted else 'нужно подтверждение пользователя'}",
        details={"category": category.value, "confidence": confidence, "rationale": rationale, "accepted": accepted},
        conversation_id=conversation_id,
    )
    db.commit()
    return tx, accepted


# ---------- Платежи ----------


def get_payment(db: Session, payment_id: int) -> Payment:
    p = db.get(Payment, payment_id)
    if p is None:
        raise NotFound(f"Платёж #{payment_id} не найден", payment_id=payment_id)
    return p


def payment_transaction_id(db: Session, payment: Payment) -> int | None:
    return db.scalar(select(Transaction.id).where(Transaction.payment_id == payment.id))


def create_payment(
    db: Session,
    *,
    counterparty_id: int,
    amount_minor: int,
    purpose: str,
    tax_period: str | None = None,
    account_id: int | None = None,
    initiated_by: str = "agent",
    conversation_id: str | None = None,
) -> Payment:
    if amount_minor <= 0:
        raise ValidationFailed("Сумма платежа должна быть больше нуля", amount=from_minor(amount_minor))
    account = get_account(db, account_id)
    cp = get_counterparty(db, counterparty_id)
    if tax_period:
        parse_period(tax_period)
    if account.balance_minor < amount_minor:
        audit.log(
            db,
            actor=initiated_by,
            action="payment.rejected",
            entity="counterparty",
            entity_id=cp.id,
            summary=f"Отказ в создании платежа {fmt_byn(amount_minor)} → {cp.name}: недостаточно средств",
            details={"amount": str(from_minor(amount_minor)), "balance": str(from_minor(account.balance_minor))},
            conversation_id=conversation_id,
        )
        db.commit()
        raise InsufficientFunds(
            "Недостаточно средств на счёте",
            balance=float(from_minor(account.balance_minor)),
            amount=float(from_minor(amount_minor)),
            shortfall=float(from_minor(amount_minor - account.balance_minor)),
        )
    payment = Payment(
        account_id=account.id,
        counterparty_id=cp.id,
        amount_minor=amount_minor,
        purpose=purpose.strip(),
        tax_period=tax_period,
        status="pending_confirmation",
        confirm_token=secrets.token_urlsafe(24),
        initiated_by=initiated_by,
        created_at=clock.now(),
    )
    payment.counterparty = cp
    db.add(payment)
    db.flush()
    audit.log(
        db,
        actor=initiated_by,
        action="payment.created",
        entity="payment",
        entity_id=payment.id,
        summary=f"Создан платёж #{payment.id}: {fmt_byn(amount_minor)} → {cp.name}. Ожидает подтверждения пользователя",
        details={"amount": str(from_minor(amount_minor)), "counterparty": cp.name, "purpose": payment.purpose,
                 "status": payment.status},
        conversation_id=conversation_id,
    )
    db.commit()
    return payment


def confirm_payment(db: Session, payment_id: int, token: str, conversation_id: str | None = None) -> Payment:
    """Единственное место, где списываются деньги. Вызывается кнопкой «Подтвердить» в UI."""
    payment = get_payment(db, payment_id)
    if payment.status != "pending_confirmation":
        raise InvalidState(f"Платёж #{payment.id} уже в статусе «{payment.status}»", status=payment.status)
    if not secrets.compare_digest(payment.confirm_token, token):
        audit.log(db, actor="user", action="payment.confirm_denied", entity="payment", entity_id=payment.id,
                  summary=f"Неверный токен подтверждения для платежа #{payment.id}", conversation_id=conversation_id)
        db.commit()
        raise InvalidToken("Неверный токен подтверждения")
    account = get_account(db, payment.account_id)
    if account.balance_minor < payment.amount_minor:
        payment.status = "failed"
        payment.failure_reason = "Недостаточно средств на момент подтверждения"
        payment.decided_at = clock.now()
        audit.log(db, actor="system", action="payment.failed", entity="payment", entity_id=payment.id,
                  summary=f"Платёж #{payment.id} не исполнен: недостаточно средств", conversation_id=conversation_id)
        db.commit()
        raise InsufficientFunds(
            "Недостаточно средств на момент подтверждения",
            balance=float(from_minor(account.balance_minor)),
            amount=float(from_minor(payment.amount_minor)),
        )
    tx = record_transaction(
        db,
        account=account,
        direction="out",
        amount_minor=payment.amount_minor,
        purpose=payment.purpose,
        booked_at=clock.now(),
        counterparty=payment.counterparty,
        tax_period=payment.tax_period,
        payment_id=payment.id,
    )
    payment.status = "executed"
    payment.decided_at = clock.now()
    payment.confirm_token = secrets.token_urlsafe(24)  # токен одноразовый
    audit.log(
        db,
        actor="user",
        action="payment.confirmed",
        entity="payment",
        entity_id=payment.id,
        summary=f"Пользователь подтвердил платёж #{payment.id}: списано {fmt_byn(payment.amount_minor)} → "
        f"{payment.counterparty.name}. Остаток {fmt_byn(account.balance_minor)}",
        details={"transaction_id": tx.id, "balance_after": str(from_minor(account.balance_minor))},
        conversation_id=conversation_id,
    )
    db.commit()
    return payment


def cancel_payment(db: Session, payment_id: int, *, actor: str, conversation_id: str | None = None) -> Payment:
    payment = get_payment(db, payment_id)
    if payment.status != "pending_confirmation":
        raise InvalidState(f"Отменить нельзя: платёж #{payment.id} в статусе «{payment.status}»", status=payment.status)
    payment.status = "cancelled"
    payment.decided_at = clock.now()
    audit.log(
        db,
        actor=actor,
        action="payment.cancelled",
        entity="payment",
        entity_id=payment.id,
        summary=f"Платёж #{payment.id} на {fmt_byn(payment.amount_minor)} → {payment.counterparty.name} отменён",
        conversation_id=conversation_id,
    )
    db.commit()
    return payment


# ---------- Налоги и книга учёта ----------


def ledger_entries(db: Session) -> list[LedgerEntry]:
    return [
        LedgerEntry(t.id, t.booked_at, t.direction, t.amount_minor, t.category, t.counterparty_name, t.purpose,
                    t.tax_period, t.needs_review)
        for t in db.scalars(select(Transaction))
    ]


def tax_summary(db: Session, period_key: str) -> tax_service.TaxSummary:
    try:
        period = parse_period(period_key)
    except ValueError as e:
        raise ValidationFailed(str(e), period=period_key) from e
    return tax_service.compute_tax(ledger_entries(db), period, TAX_CONFIG, clock.today())


def tax_due(db: Session) -> tax_service.TaxSummary:
    return tax_service.nearest_due(ledger_entries(db), TAX_CONFIG, clock.today())


def ledger(db: Session, period_key: str):
    try:
        period = parse_period(period_key)
    except ValueError as e:
        raise ValidationFailed(str(e), period=period_key) from e
    return build_ledger(ledger_entries(db), period)


def tax_authority(db: Session) -> Counterparty:
    cp = db.scalar(select(Counterparty).where(Counterparty.kind == "tax_authority"))
    if cp is None:
        raise NotFound("Налоговая инспекция не найдена в справочнике контрагентов")
    return cp

