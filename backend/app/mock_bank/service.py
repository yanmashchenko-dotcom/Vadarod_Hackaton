"""Бизнес-логика имитации банка: счета, операции, контрагенты, платежи, налоги.

Ключевое правило безопасности: create_payment создаёт только черновик (status=draft).
Деньги списываются исключительно в confirm_payment, и только после того, как
пользователь явно запросил код, ввёл его и предъявил токен из UI. У агента нет
инструментов отправки кода и подтверждения; токен и код в LLM не попадают.
"""
import secrets
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .. import audit, clock
from ..config import get_settings
from ..errors import CashGap, InsufficientFunds, InvalidState, InvalidToken, NotFound, ValidationFailed
from ..models import Account, AuditEvent, ClassificationRule, Counterparty, Document, Invoice, OtpChallenge, Payment, Transaction
from ..services import forecast as forecast_service
from ..services import otp as otp_service
from ..services import payroll
from ..services import tax as tax_service
from ..services.classification import CATEGORIES, Category, TxFacts, UserRule, classify
from ..services.ledger import LedgerEntry, build_ledger
from ..services.money import fmt_byn, from_minor
from ..services.periods import parse_period
from ..services.tax_config import TAX_CONFIG
from . import search as cp_search

# ---------- Счета ----------

TAX_RESERVE_NUMBER = "BY93BPSB30120000000009330001"
SAVINGS_NUMBER = "BY03BPSB30121692710539330020"
RISK_INTERNAL_BANK = "Имитация банка RISK"
BATCH_RECIPIENT = "RISK-BATCH"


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
    return list(db.scalars(select(Counterparty).where(
        Counterparty.bank_name != RISK_INTERNAL_BANK, Counterparty.kind != "employee",
    ).order_by(Counterparty.name)))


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
    invoice_id: int | None = None,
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
        invoice_id=invoice_id,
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
    return db.scalar(select(func.min(Transaction.id)).where(Transaction.payment_id == payment.id))


def _reserve_candidates():
    return select(Transaction).where(
        Transaction.direction == "in", Transaction.category == Category.REVENUE.value,
        Transaction.needs_review.is_(False),
    )


def _reserve_pending(db: Session, transaction_id: int) -> Payment | None:
    return db.scalar(select(Payment).where(
        Payment.reserve_transaction_id == transaction_id,
        Payment.status.in_(("draft", "awaiting_otp", "pending_confirmation", "executed")),
    ))


def _reserve_amount(tx: Transaction) -> int:
    return tax_service.round_minor(tx.amount_minor * TAX_CONFIG.rate)


def tax_reserve_suggestions(db: Session) -> list[dict]:
    reserved = select(Payment.reserve_transaction_id).where(
        Payment.reserve_transaction_id.is_not(None), Payment.status == "executed",
    )
    transactions = db.scalars(
        _reserve_candidates().where(Transaction.id.not_in(reserved))
        .order_by(Transaction.booked_at.desc(), Transaction.id.desc()).limit(12)
    )
    return [
        {"transaction_id": tx.id, "date": tx.booked_at, "counterparty": tx.counterparty_name,
         "income": float(from_minor(tx.amount_minor)), "amount": float(from_minor(_reserve_amount(tx))),
         "rate_percent": format(TAX_CONFIG.rate * 100, "g")}
        for tx in transactions if _reserve_amount(tx) > 0
    ]


def prepare_tax_reserve(db: Session, transaction_id: int) -> Payment:
    tx = db.scalar(_reserve_candidates().where(Transaction.id == transaction_id))
    if tx is None or _reserve_amount(tx) <= 0:
        raise ValidationFailed("Для этого поступления налоговый резерв не рассчитывается")
    existing = _reserve_pending(db, transaction_id)
    if existing is not None:
        if existing.status == "executed":
            raise InvalidState("Резерв по этому поступлению уже пополнен")
        return existing
    reserve = db.scalar(select(Account).where(Account.number == TAX_RESERVE_NUMBER))
    cp = db.scalar(select(Counterparty).where(Counterparty.iban == TAX_RESERVE_NUMBER))
    if reserve is None or cp is None:
        raise NotFound("Счёт налоговой копилки не найден")
    return create_payment(
        db, counterparty_id=cp.id, amount_minor=_reserve_amount(tx), account_id=tx.account_id,
        purpose=f"Перевод между своими счетами: налоговая копилка по операции №{tx.id}",
        initiated_by="user", destination_account_id=reserve.id, reserve_transaction_id=tx.id,
    )


def _internal_counterparty(db: Session, number: str, title: str) -> Counterparty:
    cp = db.scalar(select(Counterparty).where(Counterparty.iban == number))
    if cp is None:
        cp = Counterparty(name=title, unp="000000000", iban=number, bank_name=RISK_INTERNAL_BANK, kind="own")
        db.add(cp)
        db.flush()
    return cp


def prepare_savings(db: Session, direction: str, amount_minor: int | None,
                    conversation_id: str | None) -> Payment:
    main = primary_account(db)
    savings = db.scalar(select(Account).where(Account.number == SAVINGS_NUMBER))
    if savings is None:
        # В старых демобазах у этого же вида счёта другой IBAN.
        candidates = db.scalars(select(Account).where(
            Account.title == "Накопительный счёт", Account.is_primary.is_(False),
            Account.currency == main.currency, Account.number != TAX_RESERVE_NUMBER,
        ).limit(2)).all()
        if not candidates:
            raise NotFound("Накопительный счёт не найден")
        if len(candidates) > 1:
            raise ValidationFailed("Найдено несколько накопительных счетов. Уточните счёт.")
        savings = candidates[0]
    source, destination = (main, savings) if direction == "deposit" else (savings, main)
    if direction == "deposit":
        safe = round(payment_risk(db, source, 0)["safe_amount"] * 100)
        if amount_minor is None:
            amount_minor = safe
        if amount_minor > safe:
            raise ValidationFailed("Сумма превышает свободный остаток после обязательных расходов",
                                   free_amount=float(from_minor(safe)))
    if not amount_minor:
        raise ValidationFailed("Укажите сумму для возврата накоплений или проверьте свободный остаток")
    cp = _internal_counterparty(db, destination.number, destination.title)
    return create_payment(
        db, counterparty_id=cp.id, account_id=source.id, amount_minor=amount_minor,
        purpose=f"Перевод между своими счетами: {destination.title}",
        destination_account_id=destination.id, conversation_id=conversation_id,
    )


def unpaid_invoices(db: Session, date_from: date, date_to: date) -> list[Invoice]:
    if date_to < date_from or (date_to - date_from).days > 31:
        raise ValidationFailed("Укажите корректный период для счетов, не больше 32 дней")
    paid = select(Transaction.invoice_id).where(Transaction.invoice_id.is_not(None))
    return list(db.scalars(select(Invoice).where(
        Invoice.received_at >= datetime.combine(date_from, time.min),
        Invoice.received_at <= datetime.combine(date_to, time.max),
        Invoice.id.not_in(paid),
    ).order_by(Invoice.received_at, Invoice.id)))


def prepare_batch(db: Session, date_from: date, date_to: date, exclude: list[str],
                  conversation_id: str | None) -> Payment:
    candidates = unpaid_invoices(db, date_from, date_to)
    excluded_ids: set[int] = set()
    for name in exclude:
        normalized = cp_search.normalize(name)
        matches = [invoice for invoice in candidates
                   if cp_search.normalize(invoice.counterparty.name) == normalized or invoice.counterparty.unp == name]
        parties = {invoice.counterparty_id for invoice in matches}
        if len(parties) != 1:
            raise ValidationFailed(f"Исключение «{name}» не найдено однозначно среди счетов. Уточните название или УНП.")
        excluded_ids.update(invoice.id for invoice in matches)
    selected = [invoice for invoice in candidates if invoice.id not in excluded_ids]
    if not selected or len(selected) > 20:
        raise ValidationFailed("Нужно от 1 до 20 неоплаченных счетов. Уточните период или исключения.")
    cp = _internal_counterparty(db, BATCH_RECIPIENT, "Пакет счетов")
    return create_payment(
        db, counterparty_id=cp.id, amount_minor=sum(invoice.amount_minor for invoice in selected),
        purpose=f"Пакет счетов за {date_from.isoformat()}–{date_to.isoformat()}",
        invoice_ids=[invoice.id for invoice in selected], conversation_id=conversation_id,
    )


def prepare_salary_batch(db: Session, exclusions: list[str], conversation_id: str) -> Payment | None:
    excluded = set()
    for name in exclusions:
        matches = payroll.employees_by_name(name)
        if len(matches) != 1:
            raise ValidationFailed(f"Уточни, кого исключить: «{name}». Укажи фамилию сотрудника.")
        excluded.add(matches[0].iban)

    today = clock.today()
    statuses = payroll.monthly_salary_status(db, today)
    items = []
    for employee in payroll.EMPLOYEES:
        recipient = payroll.counterparty(db, employee)
        if recipient is None or employee.iban in excluded or recipient.id in statuses:
            continue
        amount, _ = payroll.usual_salary(db, employee, recipient.id)
        items.append({"counterparty_id": recipient.id, "amount_minor": amount})
    if not items:
        return None

    cp = _internal_counterparty(db, "RISK-PAYROLL", payroll.BATCH_PURPOSE)
    return create_payment(
        db, counterparty_id=cp.id, amount_minor=sum(item["amount_minor"] for item in items),
        purpose=payroll.BATCH_PURPOSE, salary_items=items, conversation_id=conversation_id,
    )


def payment_risk(db: Session, account: Account, amount_minor: int,
                 invoice_ids: list[int] | None = None) -> dict:
    today = clock.today()
    horizon_days = 60
    end = today + timedelta(days=horizon_days)
    payments = forecast_service.planned_payments(db, today, end, invoice_ids)
    tax_minor = sum(row["minor"] for row in payments if row["source"] == "tax_api")
    planned_minor = sum(row["minor"] for row in payments) - tax_minor
    reserve = db.scalar(select(Account.balance_minor).where(Account.number == TAX_RESERVE_NUMBER)) or 0
    reserved_minor = min(tax_minor, max(0, reserve))
    protected = planned_minor + tax_minor - reserved_minor
    safe = max(0, account.balance_minor - protected)
    shortfall = max(0, protected + amount_minor - account.balance_minor)
    can_pay = min(amount_minor, safe)

    deferred_date = None
    if shortfall and amount_minor:
        projected_inflow = 0
        for day, revenue in forecast_service.expected_revenue(db, today, end):
            projected_inflow += revenue
            if projected_inflow >= shortfall:
                deferred_date = day.isoformat()
                break
    return {
        "horizon_days": horizon_days,
        "planned_outflows": float(from_minor(planned_minor)), "tax_due": float(from_minor(tax_minor)),
        "tax_reserved": float(from_minor(reserved_minor)), "safe_amount": float(from_minor(safe)),
        "shortfall": float(from_minor(shortfall)), "can_pay_now": float(from_minor(can_pay)),
        "remaining": float(from_minor(amount_minor - can_pay)),
        "deferred_date": deferred_date,
        "explanation": (
            "Сумма сейчас рассчитана по текущему остатку с учётом обязательных расходов. "
            "Дата остатка ориентировочная. Перед оплатой проверьте, поступила ли выручка."
        ),
    }


def payment_shortfall_text(balance: float, amount: float, risk: dict | None, *, has_draft: bool) -> str:
    def money(value: float) -> str:
        return fmt_byn(round(value * 100))

    if amount > balance:
        lines = [f"На счёте {money(balance)}, а для полной оплаты нужно {money(amount)}. "
                 f"Не хватает {money(amount - balance)}."]
    else:
        lines = ["На сам платёж денег хватает, но после него не хватит средств на обязательные расходы."]
    if risk:
        planned = risk["planned_outflows"]
        tax = risk["tax_due"]
        reserved = risk["tax_reserved"]
        lines.append(
            f"В ближайшие {risk['horizon_days']} дней запланированы платежи на {money(planned)} "
            f"и налоги на {money(tax)}. В налоговой копилке учтено {money(reserved)}. "
            f"С учётом этих расходов дефицит составит {money(risk['shortfall'])}."
        )
        if risk["can_pay_now"] > 0:
            action = "Выбери частичную оплату в карточке" if has_draft else "Можно подготовить отдельный платёж на эту сумму"
            lines.append(f"Сейчас можно оплатить {money(risk['can_pay_now'])}. "
                         f"Остаток {money(risk['remaining'])} можно оплатить после поступлений. {action}.")
        else:
            lines.append("Сейчас свободного остатка для частичной оплаты нет. Попробуй после поступления средств.")
    return "\n\n".join(lines)


def current_payment_risk(db: Session, payment: Payment, account: Account) -> dict | None:
    if payment.counterparty.kind == "tax_authority":
        return None
    if payment.destination_account_id and (not account.is_primary or payment.reserve_transaction_id is not None):
        return None
    risk = payment_risk(db, account, payment.amount_minor, payment.invoice_ids)
    risk["partial_available"] = (payment.destination_account_id is None and not payment.invoice_ids
                                 and not (payment.decision_context or {}).get("salary_items") and risk["can_pay_now"] > 0)
    return risk


def _require_safe_payment(db: Session, payment: Payment, account: Account) -> None:
    risk = current_payment_risk(db, payment, account)
    if risk and risk["shortfall"] > 0:
        raise CashGap("Полная сумма заблокирована: не хватает средств на обязательные платежи.",
                      risk=risk, balance=float(from_minor(account.balance_minor)))
    payment.decision_context = {**(payment.decision_context or {}), "risk": risk}


def _draft_context(db: Session, conversation_id: str | None, risk: dict | None) -> dict:
    if conversation_id is None:
        return {"risk": risk}
    request = db.scalar(select(AuditEvent).where(
        AuditEvent.conversation_id == conversation_id, AuditEvent.action == "agent.request",
    ).order_by(AuditEvent.id.desc()).limit(1))
    steps = [] if request is None else list(db.scalars(select(AuditEvent.summary).where(
        AuditEvent.conversation_id == conversation_id, AuditEvent.action == "agent.tool_call",
        AuditEvent.id > request.id, AuditEvent.details["ok"].as_boolean().is_(True),
    ).order_by(AuditEvent.id)))
    return {"request": request.summary if request else "", "steps": steps, "risk": risk}


def prepare_partial_payment(db: Session, payment_id: int, token: str,
                            conversation_id: str | None = None) -> Payment:
    payment = get_payment(db, payment_id)
    if (payment.status not in {"draft", "awaiting_otp", "pending_confirmation"} or payment.destination_account_id or payment.invoice_ids
            or (payment.decision_context or {}).get("salary_items") or not (payment.decision_context or {}).get("risk")):
        raise InvalidState("Частичную оплату можно выбрать для обычного неподписанного платежа")
    if not secrets.compare_digest(payment.confirm_token, token):
        raise InvalidToken("Неверный токен подтверждения")
    account = get_account(db, payment.account_id)
    risk = payment_risk(db, account, payment.amount_minor)
    suggested = round(risk["can_pay_now"] * 100)
    if suggested <= 0 or suggested >= payment.amount_minor:
        raise InvalidState("Сейчас нет подходящей частичной суммы. Проверьте свежий баланс и прогноз.")
    db.execute(update(OtpChallenge).where(
        OtpChallenge.payment_id == payment.id, OtpChallenge.consumed_at.is_(None),
    ).values(consumed_at=clock.now()))
    db.refresh(payment)
    if payment.status not in {"draft", "awaiting_otp", "pending_confirmation"} or not secrets.compare_digest(payment.confirm_token, token):
        raise InvalidState("Черновик уже изменён или обработан. Проверьте его статус.")
    previous = payment.amount_minor
    payment.status = "draft"
    payment.amount_minor = suggested
    payment.confirm_token = secrets.token_urlsafe(24)
    payment.decision_context = {
        **(payment.decision_context or {}), "risk": payment_risk(db, account, suggested),
        "original_amount": (payment.decision_context or {}).get("original_amount", float(from_minor(previous))),
        "deferred_amount": round((payment.decision_context or {}).get("deferred_amount", 0) + float(from_minor(previous - suggested)), 2),
        "deferred_date": risk["deferred_date"],
    }
    if payment.document_id:
        doc = db.get(Document, payment.document_id)
        if doc is not None:
            doc.attributes = {**doc.attributes, "COMMON_COLUMNS_AMOUNT": str(from_minor(suggested))}
            doc.updated_at = clock.now()
    audit.log(db, actor="user", action="payment.partial_selected", entity="payment", entity_id=payment.id,
              summary=f"Для платежа #{payment.id} выбрана частичная сумма {fmt_byn(suggested)}",
              details={"original_amount": float(from_minor(previous)), "amount": float(from_minor(suggested))},
              conversation_id=conversation_id)
    db.commit()
    return payment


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
    document_id: int | None = None,
    destination_account_id: int | None = None,
    reserve_transaction_id: int | None = None,
    invoice_ids: list[int] | None = None,
    salary_items: list[dict] | None = None,
    commit: bool = True,
) -> Payment:
    """Создаёт черновик. Деньги не списываются и даже не резервируются."""
    if amount_minor <= 0:
        raise ValidationFailed("Сумма платежа должна быть больше нуля", amount=from_minor(amount_minor))
    account = get_account(db, account_id)
    cp = get_counterparty(db, counterparty_id)
    if cp.bank_name == RISK_INTERNAL_BANK and destination_account_id is None and not (invoice_ids or salary_items):
        raise ValidationFailed("Выберите отдельный сценарий для внутреннего перевода или пакета счетов")
    if tax_period:
        parse_period(tax_period)
        if cp.kind == "tax_authority" and account_id is None:
            reserve = db.scalar(select(Account).where(Account.number == TAX_RESERVE_NUMBER))
            if reserve and reserve.balance_minor >= amount_minor:
                account = reserve
    risk = None
    if destination_account_id is None and cp.kind != "tax_authority":
        risk = payment_risk(db, account, amount_minor, invoice_ids)
    can_split = risk and not (invoice_ids or salary_items) and risk["can_pay_now"] > 0 and risk["deferred_date"]
    if account.balance_minor < amount_minor and not can_split:
        audit.log(
            db,
            actor=initiated_by,
            action="payment.rejected",
            entity="counterparty",
            entity_id=cp.id,
            summary=f"Отказ в подготовке платежа {fmt_byn(amount_minor)} → {cp.name}: недостаточно средств",
            details={"amount": str(from_minor(amount_minor)), "balance": str(from_minor(account.balance_minor))},
            conversation_id=conversation_id,
        )
        if commit:
            db.commit()
        raise InsufficientFunds(
            "Недостаточно средств на счёте",
            balance=float(from_minor(account.balance_minor)),
            amount=float(from_minor(amount_minor)),
            shortfall=float(from_minor(amount_minor - account.balance_minor)), risk=risk,
        )
    context = _draft_context(db, conversation_id, risk)
    if salary_items:
        context["salary_items"] = salary_items
        context["salary_month"] = clock.today().strftime("%Y-%m")
    payment = Payment(
        account_id=account.id,
        counterparty_id=cp.id,
        amount_minor=amount_minor,
        purpose=purpose.strip(),
        tax_period=tax_period,
        status="draft",
        confirm_token=secrets.token_urlsafe(24),
        initiated_by=initiated_by,
        document_id=document_id,
        destination_account_id=destination_account_id,
        reserve_transaction_id=reserve_transaction_id,
        decision_context=context,
        invoice_ids=invoice_ids,
        created_at=clock.now(),
    )
    payment.counterparty = cp
    db.add(payment)
    db.flush()
    audit.log(
        db,
        actor=initiated_by,
        action="payment.draft_created",
        entity="payment",
        entity_id=payment.id,
        summary=f"Подготовлен черновик платежа #{payment.id}: {fmt_byn(amount_minor)} → {cp.name}. Деньги не списаны",
        details={"amount": str(from_minor(amount_minor)), "counterparty": cp.name, "purpose": payment.purpose,
                 "status": payment.status, "document_id": document_id},
        conversation_id=conversation_id,
    )
    if commit:
        db.commit()
    return payment


def send_payment_code(db: Session, payment_id: int, conversation_id: str | None = None) -> dict:
    """Явное согласие пользователя: отправить код на почту/в Telegram."""
    payment = get_payment(db, payment_id)
    if payment.status not in {"draft", "awaiting_otp", "pending_confirmation"}:
        raise InvalidState(f"Отправить код нельзя: платёж #{payment.id} в статусе «{payment.status}»", status=payment.status)
    account = get_account(db, payment.account_id)
    _require_safe_payment(db, payment, account)
    challenge = otp_service.issue(db, get_settings(), payment_id=payment.id, conversation_id=conversation_id)
    payment.status = "awaiting_otp"
    audit.log(
        db,
        actor="user",
        action="payment.code_requested",
        entity="payment",
        entity_id=payment.id,
        summary=f"Пользователь дал согласие на отправку платежа #{payment.id}: запрошен код подтверждения",
        conversation_id=conversation_id,
    )
    db.commit()
    return {
        "payment_id": payment.id,
        "status": payment.status,
        "channels": [r["channel"] for r in challenge.channel_info],
        "recipients": [r["recipient"] for r in challenge.channel_info],
        "expires_in_seconds": get_settings().otp_ttl_seconds,
    }


def confirm_payment(
    db: Session, payment_id: int, token: str, otp: str, conversation_id: str | None = None
) -> Payment:
    """Списание только после токена из UI И кода из письма/бота."""
    payment = get_payment(db, payment_id)
    if payment.status == "draft":
        raise InvalidState("Сначала отправьте код подтверждения и введите его.", status=payment.status)
    if payment.status not in {"awaiting_otp", "pending_confirmation"}:
        raise InvalidState(f"Платёж #{payment.id} уже в статусе «{payment.status}»", status=payment.status)
    if not secrets.compare_digest(payment.confirm_token, token):
        audit.log(db, actor="user", action="payment.confirm_denied", entity="payment", entity_id=payment.id,
                  summary=f"Неверный токен подтверждения для платежа #{payment.id}", conversation_id=conversation_id)
        db.commit()
        raise InvalidToken("Неверный токен подтверждения")
    otp_service.verify(db, get_settings(), payment_id=payment.id, code=otp, conversation_id=conversation_id)
    db.refresh(payment)
    if payment.status not in {"awaiting_otp", "pending_confirmation"} or not secrets.compare_digest(payment.confirm_token, token):
        raise InvalidState("Черновик уже изменён или обработан. Проверьте его статус.")
    return _execute_payment(db, payment, conversation_id=conversation_id)


def _execute_payment(db: Session, payment: Payment, *, conversation_id: str | None = None) -> Payment:
    """Единственное место, где меняется баланс. Вызывается только после OTP."""
    account = db.scalar(select(Account).where(Account.id == payment.account_id)
                        .with_for_update().execution_options(populate_existing=True))
    if account is None:
        raise NotFound("Счёт платежа не найден")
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
    _require_safe_payment(db, payment, account)
    if payment.reserve_transaction_id is not None:
        duplicate = db.scalar(select(Payment.id).where(
            Payment.reserve_transaction_id == payment.reserve_transaction_id,
            Payment.id != payment.id, Payment.status == "executed",
        ).limit(1))
        if duplicate is not None:
            raise InvalidState("Резерв по этому поступлению уже пополнен")
    context = payment.decision_context or {}
    salary_items = context.get("salary_items", [])
    if salary_items:
        today = clock.today()
        statuses = payroll.monthly_salary_status(db, today)
        if context["salary_month"] != today.strftime("%Y-%m") or any(
            item["counterparty_id"] in statuses for item in salary_items
        ):
            raise InvalidState("Месяц или статус выплат изменился. Подготовьте новый пакет зарплат.")
        transactions = [
            record_transaction(db, account=account, direction="out", amount_minor=item["amount_minor"],
                               purpose=payroll.SALARY_PURPOSE, booked_at=clock.now(),
                               counterparty=get_counterparty(db, item["counterparty_id"]), payment_id=payment.id)
            for item in salary_items
        ]
    elif payment.invoice_ids:
        invoices = [db.get(Invoice, invoice_id) for invoice_id in payment.invoice_ids]
        already_paid = db.scalar(select(Transaction.id).where(
            Transaction.invoice_id.in_(payment.invoice_ids)
        ).limit(1))
        if already_paid is not None or any(invoice is None for invoice in invoices):
            raise InvalidState("В пакете изменился состав или один из счетов уже оплачен. Создайте новый пакет.")
        if sum(invoice.amount_minor for invoice in invoices) != payment.amount_minor:
            raise InvalidState("Суммы счетов изменились. Создайте новый пакет.")
        transactions = [
            record_transaction(db, account=account, direction="out", amount_minor=invoice.amount_minor,
                               purpose=invoice.purpose, booked_at=clock.now(), counterparty=invoice.counterparty,
                               invoice_id=invoice.id, payment_id=payment.id)
            for invoice in invoices
        ]
    else:
        transactions = [record_transaction(
            db,
            account=account,
            direction="out",
            amount_minor=payment.amount_minor,
            purpose=payment.purpose,
            booked_at=clock.now(),
            counterparty=payment.counterparty,
            tax_period=payment.tax_period,
            payment_id=payment.id,
        )]
    tx = transactions[0]
    if payment.destination_account_id is not None:
        destination = get_account(db, payment.destination_account_id)
        credit = record_transaction(
            db, account=destination, direction="in", amount_minor=payment.amount_minor,
            purpose=payment.purpose, booked_at=clock.now(), counterparty_name=account.title, rules=[],
        )
        apply_classification(tx, [])
        apply_classification(credit, [])
    payment.status = "executed"
    payment.decided_at = clock.now()
    payment.confirm_token = secrets.token_urlsafe(24)  # токен одноразовый
    if payment.document_id:
        doc = db.get(Document, payment.document_id)
        if doc is not None:
            doc.status = "Исполнен"
            doc.updated_at = clock.now()
    reason = "Пользователь подтвердил реквизиты одноразовым кодом."
    steps = list(context.get("steps", []))
    if payment.reserve_transaction_id:
        reason = "Часть выручки отложена на отдельный счёт по демо-ставке налога."
        steps.append("Рассчитал резерв по выбранному поступлению.")
    elif payment.destination_account_id:
        reason = "Пользователь подтвердил движение средств между собственными счетами."
    if payment.invoice_ids:
        reason = f"Пользователь подписал {len(payment.invoice_ids)} счёта одним кодом."
        steps.append("Сформировал пакет из неоплаченных счетов с учётом исключений.")
    if salary_items:
        reason = "Пользователь подтвердил пакет зарплат одним кодом."
        steps.append(f"Подготовил выплаты для {len(salary_items)} сотрудников с учётом исключений.")
    if context.get("risk") is not None:
        steps.append("Сопоставил баланс, плановые платежи и налоговый резерв.")
        if context.get("deferred_amount"):
            reason = (f"Пользователь выбрал частичную оплату для сохранения резерва. "
                      f"Остаток к будущей оплате: {fmt_byn(round(context['deferred_amount'] * 100))}.")
    steps.extend(["Проверил одноразовый код.", "Провёл операцию в симуляции банка."])
    receipt = {
        "payment_id": payment.id, "transaction_id": tx.id, "transaction_ids": [item.id for item in transactions],
        "amount": float(from_minor(payment.amount_minor)), "counterparty": payment.counterparty.name,
        "purpose": payment.purpose, "request": context.get("request") or payment.purpose,
        "steps": steps, "reason": reason, "executed_at": payment.decided_at.isoformat(),
    }
    audit.log(
        db,
        actor="user",
        action="payment.confirmed",
        entity="payment",
        entity_id=payment.id,
        summary=f"Пользователь подтвердил платёж #{payment.id}: списано {fmt_byn(payment.amount_minor)} → "
        f"{payment.counterparty.name}. Остаток {fmt_byn(account.balance_minor)}",
        details={"transaction_id": tx.id, "balance_after": str(from_minor(account.balance_minor)),
                 "second_factor": "otp", "receipt": receipt},
        conversation_id=conversation_id,
    )
    db.commit()
    return payment


def cancel_payment(db: Session, payment_id: int, *, actor: str, conversation_id: str | None = None) -> Payment:
    payment = get_payment(db, payment_id)
    if payment.status not in {"draft", "awaiting_otp", "pending_confirmation"}:
        raise InvalidState(f"Отменить нельзя: платёж #{payment.id} в статусе «{payment.status}»", status=payment.status)
    if payment.document_id:
        doc = db.get(Document, payment.document_id)
        if doc is not None:
            doc.status = "Отклонен"
            doc.updated_at = clock.now()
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

