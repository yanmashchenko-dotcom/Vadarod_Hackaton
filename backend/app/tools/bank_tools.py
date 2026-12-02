"""Инструменты агента — тонкие обёртки над сервисом mock bank.

Описания подробные: по ним LLM решает, какой инструмент вызвать и в каком порядке.
ВАЖНО: инструмента подтверждения платежа здесь нет и быть не должно. Токен
подтверждения уходит только в UI (ui_event), в данные для LLM он не попадает.
"""
import re
import uuid
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..errors import InsufficientFunds, NotFound, ValidationFailed

from sqlalchemy import select

from ..errors import DemoApiFailure
from ..integration.bridge import (account_dict, counterparty_dict, document_dict,
                                  ensure_local_accounts, ensure_local_counterparty,
                                  transaction_dict)
from ..integration.factory import get_provider
from ..mock_bank import documents as doc_service
from ..mock_bank import search as cp_search
from ..mock_bank import serializers as ser
from ..mock_bank import service
from ..models import Transaction
from ..services import forecast as forecast_service, tax_draft
from ..services.classification import CATEGORIES, Category, classify
from ..services.money import fmt_byn, from_minor, to_minor
from .registry import Tool, ToolContext, ToolOutput, ToolRegistry

CATEGORY_HELP = "; ".join(f"{c.value} — {i.title}" for c, i in CATEGORIES.items())


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _tx_brief(t) -> dict:
    o = ser.transaction_out(t)
    return {
        "id": o.id, "date": o.booked_at.date().isoformat(), "direction": o.direction, "amount_byn": o.amount,
        "counterparty": o.counterparty_name, "purpose": o.purpose, "category": o.category,
        "category_title": o.category_title, "category_reason": o.category_reason, "needs_review": o.needs_review,
        "source": o.source,
    }


def _bank(ctx: ToolContext):
    return ctx.bank if ctx.bank is not None else get_provider(ctx.settings)


def _external(ctx: ToolContext) -> bool:
    return ctx.settings.data_source.strip().lower() == "api"


def _ensure_payment_accounts(ctx: ToolContext) -> None:
    """В API-режиме создаёт локальные счета для черновика платежа (только по требованию)."""
    if not _external(ctx):
        return
    ensure_local_accounts(ctx.db, _bank(ctx).list_accounts(ctx.settings.owner_client_id))
    ctx.db.flush()


def _payment_for_llm(ctx: ToolContext, p) -> dict:
    data = ser.payment_out(ctx.db, p).model_dump(mode="json")
    data.pop("confirm_token", None)
    if data["risk"] and not data["risk"]["shortfall"]:
        data.pop("risk")
    if not data["receipt"]:
        data.pop("receipt")
    if not data["invoices"]:
        data.pop("invoices")
    return data


# ---------- get_balance ----------

class NoParams(_Params):
    pass


def get_balance(ctx: ToolContext, _: NoParams) -> ToolOutput:
    if _external(ctx):
        accs = _bank(ctx).list_accounts(ctx.settings.owner_client_id)
        if not accs:
            raise NotFound("В банковском источнике нет счетов клиента")
        primary = next((a for a in accs if a.is_primary), accs[0])
        data = {"primary_account": account_dict(primary), "accounts": [account_dict(a) for a in accs],
                "currency": "BYN", "source": "bank_api"}
        rows = [(a.title, a.balance_minor) for a in accs]
    else:
        accs = service.accounts(ctx.db)
        primary = service.primary_account(ctx.db)
        data = {"primary_account": ser.account_out(primary).model_dump(),
                "accounts": [ser.account_out(a).model_dump() for a in accs], "currency": "BYN"}
        rows = [(a.title, a.balance_minor) for a in accs]
    summary = "Текущие остатки по счетам:\n" + "\n".join(
        f"• {title} — {fmt_byn(balance)}" for title, balance in rows
    )
    return ToolOutput(data, summary)


# ---------- list_transactions ----------

class ListTransactionsParams(_Params):
    limit: int = Field(10, ge=1, le=50, description="Сколько операций вернуть (самые свежие первыми)")
    date_from: date | None = Field(None, description="Начало периода, ГГГГ-ММ-ДД")
    date_to: date | None = Field(None, description="Конец периода включительно, ГГГГ-ММ-ДД")
    direction: Literal["in", "out"] | None = Field(None, description="in — поступления, out — списания")
    category: Category | None = Field(None, description=f"Фильтр по категории: {CATEGORY_HELP}")
    needs_review: bool | None = Field(None, description="true — только операции, категорию которых нужно уточнить")
    counterparty_id: int | None = Field(None, description="Только операции с этим контрагентом")
    all_accounts: bool = Field(False, description="true — по всем своим счетам, иначе только основной")


def list_transactions(ctx: ToolContext, p: ListTransactionsParams) -> ToolOutput:
    if _external(ctx):
        provider = _bank(ctx)
        accs = provider.list_accounts(ctx.settings.owner_client_id)
        selected = accs if p.all_accounts else accs[:1]
        items = []
        for account in selected:
            items.extend(provider.list_transactions(
                account.number, date_from=p.date_from, date_to=p.date_to, limit=p.limit,
            ))
        if p.direction:
            items = [t for t in items if t.direction == p.direction]
        if p.category:
            items = [t for t in items if t.category == p.category.value]
        if p.needs_review is not None:
            items = [t for t in items if t.needs_review == p.needs_review]
        items = sorted(items, key=lambda t: t.booked_at, reverse=True)[:p.limit]
        return ToolOutput({"items": [transaction_dict(t) for t in items], "returned": len(items),
                           "total_matching": len(items), "source": "bank_api"},
                          f"Найдено операций: {len(items)}")
    account_id = None if p.all_accounts else service.primary_account(ctx.db).id
    items, total = service.list_transactions(
        ctx.db, limit=p.limit, date_from=p.date_from, date_to=p.date_to, direction=p.direction,
        category=p.category.value if p.category else None, needs_review=p.needs_review,
        counterparty_id=p.counterparty_id, account_id=account_id,
    )
    return ToolOutput({"items": [_tx_brief(t) for t in items], "returned": len(items), "total_matching": total},
                      f"Найдено операций: {total}, показано {len(items)}")


# ---------- find_counterparty ----------

class FindCounterpartyParams(_Params):
    query: str = Field(min_length=2, max_length=120, description="Название получателя или УНП (9 цифр), как сказал пользователь")


def _find_counterparty_external(ctx: ToolContext, p: FindCounterpartyParams) -> ToolOutput:
    provider = _bank(ctx)
    infos = provider.list_counterparties(ctx.settings.owner_client_id)
    if p.query.isdigit() and len(p.query) == 9:
        hits = [info for info in infos if info.unp == p.query]
        if hits:
            matches = []
            for info in hits:
                local = ensure_local_counterparty(ctx.db, info)
                matches.append({**counterparty_dict(info), "id": local.id, "score": 1.0,
                                "reliability": ser.counterparty_check(local).model_dump()})
            return ToolOutput({"query": p.query, "matches": matches, "exact": True,
                               "ambiguous": False, "note": "Найдено по УНП.", "source": "bank_api"},
                              f"Найден: {matches[0]['name']}")
    # Ищем по данным банка, а локальную карточку создаём только для выбранных
    # кандидатов — иначе в API-режиме получился бы кэш всего справочника.
    candidates = {-(i + 1): info for i, info in enumerate(infos)}
    result = cp_search.search(p.query, [(key, info.name) for key, info in candidates.items()])
    matches = []
    for match in result.matches:
        info = candidates[match.id]
        local = ensure_local_counterparty(ctx.db, info)
        matches.append({**counterparty_dict(info), "id": local.id, "score": match.score,
                        "reliability": ser.counterparty_check(local).model_dump()})
    summary = (f"Найден: {matches[0]['name']}" if matches else f"«{p.query}» не найден")
    return ToolOutput({"query": p.query, "matches": matches, "exact": result.exact,
                       "ambiguous": result.ambiguous, "note": result.note, "source": "bank_api"},
                      summary)


def find_counterparty(ctx: ToolContext, p: FindCounterpartyParams) -> ToolOutput:
    if _external(ctx):
        return _find_counterparty_external(ctx, p)
    result, by_id = service.search_counterparties(ctx.db, p.query)
    matches = [{**ser.counterparty_out(by_id[m.id]).model_dump(), "score": m.score, "reliability": ser.counterparty_check(by_id[m.id]).model_dump()} for m in result.matches]
    if not result.exact:
        names = ctx.db.scalars(select(Transaction.counterparty_name).where(
            Transaction.counterparty_id.is_(None)
        ).distinct().order_by(Transaction.counterparty_name))
        query = cp_search.normalize(p.query)
        history_name = next((name for name in names if cp_search.normalize(name) == query), None)
        if history_name:
            note = (f"«{history_name}» найден в истории операций. В этих записях нет УНП и счёта "
                    "получателя. Для нового перевода запроси платёжные реквизиты.")
            return ToolOutput({
                "query": p.query, "matches": [], "exact": False, "ambiguous": False,
                "history_match": {"name": history_name, "has_payment_details": False}, "note": note,
            }, note)
    query_words = set(cp_search.normalize(p.query).split())
    short_name_matches = [
        match for match in matches
        if query_words and query_words <= set(cp_search.normalize(match["name"]).split())
    ]
    if len(short_name_matches) > 1 and not re.search(cp_search.LEGAL_FORMS, p.query.lower()):
        return ToolOutput({
            "query": p.query, "matches": short_name_matches, "exact": False, "ambiguous": True,
            "note": "Короткое название подходит нескольким получателям. Попроси выбрать по названию или УНП.",
        }, f"Нужно выбрать получателя: {len(short_name_matches)} варианта")
    if not matches:
        summary = f"«{p.query}» не найден"
    elif result.ambiguous:
        summary = f"Неоднозначно: {len(matches)} похожих"
    else:
        summary = f"Найден: {matches[0]['name']}" + (" (есть похожие)" if "похожие" in result.note else "")
    return ToolOutput({"query": p.query, "matches": matches, "exact": result.exact, "ambiguous": result.ambiguous,
                       "note": result.note}, summary)


# ---------- create_payment ----------

class CreatePaymentParams(_Params):
    counterparty_id: int = Field(gt=0, description="Положительный id подтверждённого получателя из matches инструмента find_counterparty")
    amount: Decimal = Field(gt=0, le=Decimal("1000000"), description="Сумма в BYN, например 1200 или 1200.50")
    purpose: str = Field(min_length=3, max_length=210, description="Назначение платежа на русском")
    tax_period: str | None = Field(None, pattern=r"^\d{4}-(\d{2}|Q[1-4])$",
                                   description="Только для уплаты налога: период ГГГГ-ММ или ГГГГ-QN")


def create_payment(ctx: ToolContext, p: CreatePaymentParams) -> ToolOutput:
    _ensure_payment_accounts(ctx)
    try:
        payment = service.create_payment(
            ctx.db, counterparty_id=p.counterparty_id, amount_minor=to_minor(p.amount), purpose=p.purpose,
            tax_period=p.tax_period, initiated_by="agent", conversation_id=ctx.conversation_id,
        )
    except InsufficientFunds as error:
        details = error.details
        message = service.payment_shortfall_text(
            details["balance"], details["amount"], details.get("risk"), has_draft=False,
        )
        raise InsufficientFunds(message, **details) from error
    data = _payment_for_llm(ctx, payment)
    risk = data.get("risk")
    summary = f"Платёж #{payment.id} на {fmt_byn(payment.amount_minor)} ждёт подтверждения"
    data["next_step"] = "Пользователь проверит реквизиты и подпишет черновик одноразовым кодом."
    if risk:
        summary = service.payment_shortfall_text(data["balance_now"], data["amount"], risk, has_draft=True)
        data["next_step"] = "Предложи варианты из risk. Если доступна частичная оплата, её можно выбрать в карточке."
    ui = ser.payment_out(ctx.db, payment, with_token=True).model_dump(mode="json")
    return ToolOutput(data, summary, ui_event={"type": "confirmation_required", "payment": ui})


# ---------- get_payment / cancel_payment ----------

class PaymentIdParams(_Params):
    payment_id: int = Field(description="Номер платежа")


def get_payment(ctx: ToolContext, p: PaymentIdParams) -> ToolOutput:
    payment = service.get_payment(ctx.db, p.payment_id)
    return ToolOutput(_payment_for_llm(ctx, payment), f"Платёж #{payment.id}: {payment.status}")


def cancel_payment(ctx: ToolContext, p: PaymentIdParams) -> ToolOutput:
    payment = service.cancel_payment(ctx.db, p.payment_id, actor="agent", conversation_id=ctx.conversation_id)
    return ToolOutput(_payment_for_llm(ctx, payment), f"Платёж #{payment.id} отменён",
                      ui_event={"type": "payment_updated", "payment_id": payment.id, "status": payment.status})


# ---------- налоги ----------

class DeclarationParams(_Params):
    request: str = Field(description="Исходная фраза пользователя с периодом, если он указан.")


def prepare_tax_declaration(ctx: ToolContext, p: DeclarationParams) -> ToolOutput:
    request = p.request.casefold()
    if re.search(r"\b(?:последний|прошлый|предыдущий) месяц\b", request):
        raise ValidationFailed("Для декларации выбери квартал, полугодие, девять месяцев или год.")
    if re.search(r"\bусн\b|упрощ[её]н", request):
        raise ValidationFailed("В RISK доступен черновик декларации ИП по подоходному налогу.")
    year, month = tax_draft.reporting_period(request)
    attachment = tax_draft.prepare(ctx.db, ctx.settings.owner_client_id, year, month)
    summary = (
        f"Готов демо-черновик декларации ИП за период 01–{month:02d}.{year}. "
        "Заполнил ФИО, УНП и период. На первой странице — банковские обороты для сверки. "
        "Налоговый расчёт, ОКЭД и инспекцию нужно заполнить по данным учёта."
    )
    return ToolOutput({"year": year, "month": month}, summary,
                      ui_event={"type": "file_ready", "file": attachment})


class TaxPeriodParams(_Params):
    period: str = Field(pattern=r"^\d{4}-(\d{2}|Q[1-4])$", description="Период: ГГГГ-ММ (месяц) или ГГГГ-QN (квартал)")


def get_tax_summary(ctx: ToolContext, p: TaxPeriodParams) -> ToolOutput:
    s = ser.tax_out(service.tax_summary(ctx.db, p.period))
    return ToolOutput(s.model_dump(), f"Налог за {s.period_label}: {s.tax:.2f} BYN, к уплате {s.due:.2f} BYN")


def get_tax_due(ctx: ToolContext, _: NoParams) -> ToolOutput:
    s = ser.tax_out(service.tax_due(ctx.db))
    authority = service.tax_authority(ctx.db)
    data = s.model_dump()
    data["tax_authority"] = ser.counterparty_out(authority).model_dump()
    return ToolOutput(data, f"Ближайший налог: {s.period_label}, к уплате {s.due:.2f} BYN до {s.payment_deadline}")


def get_ledger(ctx: ToolContext, p: TaxPeriodParams) -> ToolOutput:
    lg = ser.ledger_out(service.ledger(ctx.db, p.period))
    data = lg.model_dump()
    data["rows"] = data["rows"][:40]
    return ToolOutput(data, f"Книга за {lg.period_label}: доходы {lg.income_total:.2f}, расходы {lg.expense_total:.2f} BYN")


# ---------- классификация ----------

class TransactionIdParams(_Params):
    transaction_id: int = Field(description="id операции")


def classify_transaction(ctx: ToolContext, p: TransactionIdParams) -> ToolOutput:
    tx = service.get_transaction(ctx.db, p.transaction_id)
    data = _tx_brief(tx)
    if tx.needs_review:
        result = classify(service.facts_of(tx), service.user_rules(ctx.db))
        data["candidates"] = [{"category": c.value, "title": CATEGORIES[c].title} for c in result.candidates]
        data["next_step"] = ("Правила не определили категорию. Предложи категорию через suggest_category "
                             "с честной уверенностью 0..1, опираясь только на назначение и контрагента.")
        summary = f"Операция #{tx.id}: нужна проверка"
    else:
        summary = f"Операция #{tx.id}: {CATEGORIES[Category(tx.category)].title}"
    return ToolOutput(data, summary)


class SuggestCategoryParams(_Params):
    transaction_id: int
    category: Category = Field(description=f"Предлагаемая категория: {CATEGORY_HELP}")
    confidence: float = Field(ge=0, le=1, description="Честная уверенность 0..1")
    rationale: str = Field(min_length=3, max_length=300, description="Почему такая категория, коротко")


def suggest_category(ctx: ToolContext, p: SuggestCategoryParams) -> ToolOutput:
    threshold = ctx.settings.classification_confidence_threshold
    tx, accepted = service.apply_llm_suggestion(ctx.db, p.transaction_id, p.category, p.confidence, p.rationale,
                                                threshold, ctx.conversation_id)
    data = _tx_brief(tx) | {"accepted": accepted, "threshold": threshold}
    if not accepted:
        data["next_step"] = (f"Уверенность ниже порога {threshold:.0%}. Спроси пользователя, что это за поступление/списание, "
                             "предложив варианты, и после ответа вызови set_transaction_category с remember=true.")
    title = CATEGORIES[p.category].title
    summary = f"AI: {title} ({p.confidence:.0%}) — " + ("применено" if accepted else "спросить пользователя")
    return ToolOutput(data, summary, ui_event={"type": "transactions_changed"} if accepted else None)


class SetCategoryParams(_Params):
    transaction_id: int
    category: Category = Field(description=f"Категория со слов пользователя: {CATEGORY_HELP}")
    remember: bool = Field(True, description="Запомнить как правило для похожих операций")
    remember_by: Literal["counterparty", "keyword"] = Field(
        "counterparty", description="Правило по контрагенту или по ключевому слову из назначения")
    keyword: str | None = Field(None, max_length=100, description="Ключевое слово (обязательно для remember_by=keyword)")


def set_transaction_category(ctx: ToolContext, p: SetCategoryParams) -> ToolOutput:
    tx, created, reclassified = service.set_category(
        ctx.db, p.transaction_id, p.category, actor="agent", remember=p.remember, remember_by=p.remember_by,
        keyword=p.keyword, conversation_id=ctx.conversation_id,
    )
    data = _tx_brief(tx) | {"rule_created": created, "also_reclassified_ids": reclassified}
    summary = f"Категория #{tx.id}: {CATEGORIES[p.category].title}" + (" + правило" if created else "")
    return ToolOutput(data, summary, ui_event={"type": "transactions_changed"})


# ---------- поиск конкретной операции и подготовка платежа из неё ----------


class FindTransactionParams(_Params):
    query: str = Field(min_length=2, max_length=120,
                       description="Контрагент, назначение или часть текста операции, которую нужно найти")
    date_from: date | None = Field(None, description="Начало периода, ГГГГ-ММ-ДД")
    date_to: date | None = Field(None, description="Конец периода включительно, ГГГГ-ММ-ДД")
    direction: Literal["in", "out"] | None = Field(None, description="in — поступление, out — списание")
    limit: int = Field(10, ge=1, le=50, description="Сколько конкретных операций показать")


def find_transaction(ctx: ToolContext, p: FindTransactionParams) -> ToolOutput:
    result, _ = service.search_counterparties(ctx.db, p.query)
    cp_ids = {m.id for m in result.matches if not result.exact or m.score == 1.0}
    rows, _ = service.list_transactions(
        ctx.db, limit=200, date_from=p.date_from, date_to=p.date_to, direction=p.direction,
    )
    needle = p.query.lower()
    normalized = cp_search.normalize(p.query)
    named_rows = [tx for tx in rows if normalized and cp_search.normalize(tx.counterparty_name) == normalized]
    items = [_tx_brief(tx) for tx in named_rows[:p.limit]]
    for tx in rows if not named_rows else ():
        if cp_ids:
            if tx.counterparty_id not in cp_ids:
                continue
        elif needle not in tx.counterparty_name.lower() and needle not in tx.purpose.lower():
            continue
        items.append(_tx_brief(tx))
    items = items[:p.limit]
    data = {
        "query": p.query, "items": items, "returned": len(items),
        "ambiguous": result.ambiguous, "note": result.note,
        "next_step": ("Если пользователь просит повторить операцию, используй prepare_payment_from_transaction с её id. "
                      "Если операций нет — предложи изменить период, контрагента или направление.") if items else
                     ("Операции не найдены. Предложи пользователю изменить период, контрагента или направление — "
                      "не придумывай реквизиты."),
    }
    return ToolOutput(data, f"Найдено операций по запросу «{p.query}»: {len(items)}")


class PreparePaymentFromTransactionParams(_Params):
    transaction_id: int = Field(description="id операции из find_transaction, на основе которой готовим платёж")
    amount: Decimal | None = Field(None, gt=0, le=Decimal("1000000"),
                                   description="Если отличается от суммы операции — новая сумма в BYN")
    purpose: str | None = Field(None, min_length=3, max_length=210,
                                description="Если отличается от назначения операции — новое назначение")


def prepare_payment_from_transaction(ctx: ToolContext, p: PreparePaymentFromTransactionParams) -> ToolOutput:
    _ensure_payment_accounts(ctx)
    tx = service.get_transaction(ctx.db, p.transaction_id)
    if tx.counterparty_id is None:
        raise ValidationFailed("У найденной операции нет контрагента — уточните получателя", transaction_id=tx.id)
    amount_minor = to_minor(p.amount) if p.amount is not None else tx.amount_minor
    purpose = p.purpose or tx.purpose
    account = service.primary_account(ctx.db)
    attrs = {
        "COMMON_COLUMNS_CONTRAGENT": tx.counterparty_name,
        "COMMON_COLUMNS_AMOUNT": str(from_minor(amount_minor)),
        "PAYMENT_PURPOSE": purpose,
        "COMMON_COLUMNS_CUSTOMER_ACCOUNT": account.number,
        "COMMON_COLUMNS_CUSTOMER_UNP": "791006979",
    }
    doc = doc_service.create_document(
        ctx.db, ctx.settings.owner_client_id, attrs, idem_key=f"agent-{uuid.uuid4().hex}", commit=False
    )
    payment = service.create_payment(
        ctx.db, counterparty_id=tx.counterparty_id, amount_minor=amount_minor, purpose=purpose,
        initiated_by="agent", conversation_id=ctx.conversation_id, document_id=doc.id, commit=False,
    )
    doc.payment_id = payment.id
    doc.updated_at = clock_now()
    ctx.db.flush()
    data = {
        "document": doc_service.doc_out(doc).model_dump(mode="json"),
        "payment": _payment_for_llm(ctx, payment),
        "source_transaction": _tx_brief(tx),
        "next_step": ("Черновик готов. Покажи пользователю сумму, получателя и назначение. Деньги не списаны: "
                      "пользователь сам запросит код и подпишет платёж в карточке."),
    }
    ui = ser.payment_out(ctx.db, payment, with_token=True).model_dump(mode="json")
    return ToolOutput(
        data, f"Черновик платежа #{payment.id} на {fmt_byn(amount_minor)} → {tx.counterparty_name}",
        ui_event={"type": "confirmation_required", "payment": ui,
                  "document": doc_service.doc_out(doc).model_dump(mode="json")},
    )


def clock_now():
    from .. import clock
    return clock.now()


class DocumentIdParams(_Params):
    document_id: int = Field(description="Номер документа (черновика)")


class FillDocumentParams(_Params):
    document_id: int
    amount: Decimal | None = Field(None, gt=0, le=Decimal("1000000"), description="Новая сумма в BYN")
    purpose: str | None = Field(None, min_length=3, max_length=210, description="Новое назначение платежа")
    counterparty: str | None = Field(None, min_length=2, description="Новый получатель из справочника")


def fill_document(ctx: ToolContext, p: FillDocumentParams) -> ToolOutput:
    attrs: dict[str, str] = {}
    if p.amount is not None:
        attrs["COMMON_COLUMNS_AMOUNT"] = str(p.amount)
    if p.purpose:
        attrs["PAYMENT_PURPOSE"] = p.purpose
    if p.counterparty:
        attrs["COMMON_COLUMNS_CONTRAGENT"] = p.counterparty
    if not attrs:
        raise ValidationFailed("Нечего менять: укажите сумму, назначение или получателя")
    doc = doc_service.fill_document(
        ctx.db, ctx.settings.owner_client_id, p.document_id, attrs, idem_key=f"agent-{uuid.uuid4().hex}"
    )
    data = doc_service.doc_out(doc).model_dump(mode="json")
    payment = ser.payment_out(ctx.db, service.get_payment(ctx.db, doc.payment_id), with_token=True)
    return ToolOutput({"document": data},
                      f"Реквизиты документа #{doc.id} обновлены",
                      ui_event={"type": "draft_updated", "document_id": doc.id,
                                "document": data, "payment": payment.model_dump(mode="json")})


def get_document(ctx: ToolContext, p: DocumentIdParams) -> ToolOutput:
    if _external(ctx):
        provider = _bank(ctx)
        doc = next((d for d in provider.list_documents(ctx.settings.owner_client_id)
                    if str(d.id) == str(p.document_id)), None)
        if doc is not None:
            return ToolOutput({"document": document_dict(doc), "source": "bank_api"},
                              f"Документ #{doc.id}: {doc.status}")
    doc = doc_service.get_document(ctx.db, ctx.settings.owner_client_id, p.document_id)
    return ToolOutput({"document": doc_service.doc_out(doc).model_dump(mode="json")},
                      f"Документ #{doc.id}: {doc.status}")


# ---------- прогноз и демонстрация ошибки API ----------


class ForecastParams(_Params):
    horizon_days: int = Field(30, ge=1, le=180, description="Горизонт прогноза в днях")


def forecast_cash(ctx: ToolContext, p: ForecastParams) -> ToolOutput:
    data = forecast_service.forecast(ctx.db, p.horizon_days)
    return ToolOutput(data, f"Прогноз на {p.horizon_days} дней: {data['verdict']}")


class DemoFailureParams(_Params):
    reason: str = Field(default="проверка обработки ошибки", max_length=120)


def demo_api_failure(ctx: ToolContext, p: DemoFailureParams) -> ToolOutput:
    """Только для демо: банковский API вернул 500. Агент должен объяснить и предложить альтернативу."""
    raise DemoApiFailure("Банковский API временно недоступен. Попробуйте позже или покажите последние операции по счёту.")


class InvoicePeriodParams(_Params):
    date_from: date
    date_to: date


class BatchParams(InvoicePeriodParams):
    exclude: list[str] = Field(default_factory=list, max_length=20, description="Точные названия или УНП исключений")


class SavingsParams(_Params):
    direction: Literal["deposit", "withdraw"]
    amount: Decimal | None = Field(None, gt=0, le=Decimal("1000000"), decimal_places=2)


class YearReportParams(_Params):
    year: int = Field(ge=2000, le=2100)


def list_invoices(ctx: ToolContext, p: InvoicePeriodParams) -> ToolOutput:
    if _external(ctx):
        provider = _bank(ctx)
        rows = [inv for inv in provider.list_invoices(ctx.settings.owner_client_id)
                if inv.date and p.date_from <= inv.date <= p.date_to]
        data = [{"id": inv.id, "number": inv.number, "date": inv.date.isoformat(),
                 "due_date": inv.due_date.isoformat() if inv.due_date else None,
                 "amount": float(from_minor(inv.amount_minor)), "counterparty": inv.counterparty_name,
                 "status": inv.status} for inv in rows[:20]]
        return ToolOutput({"invoices": data, "total": len(rows), "source": "bank_api"},
                          f"Неоплаченных счетов: {len(rows)}")
    rows = service.unpaid_invoices(ctx.db, p.date_from, p.date_to)
    data = [ser.invoice_out(row).model_dump(mode="json") for row in rows[:20]]
    return ToolOutput({"invoices": data, "total": len(rows), "source": "GET /bank/invoices · демо"},
                      f"Неоплаченных счетов: {len(rows)}")


def prepare_batch(ctx: ToolContext, p: BatchParams) -> ToolOutput:
    _ensure_payment_accounts(ctx)
    payment = service.prepare_batch(ctx.db, p.date_from, p.date_to, p.exclude, ctx.conversation_id)
    return ToolOutput(
        _payment_for_llm(ctx, payment), f"Пакет из {len(payment.invoice_ids)} счетов на {fmt_byn(payment.amount_minor)}",
        ui_event={"type": "confirmation_required", "payment": ser.payment_out(ctx.db, payment, with_token=True).model_dump(mode="json")},
    )


class SalaryBatchParams(_Params):
    exclude: list[str] = Field(description="Все имена сотрудников, которых пользователь явно исключил. Если исключений нет, передай пустой список.")


def prepare_salary_batch(ctx: ToolContext, p: SalaryBatchParams) -> ToolOutput:
    payment = service.prepare_salary_batch(ctx.db, p.exclude, ctx.conversation_id)
    if payment is None:
        return ToolOutput({"prepared": False}, "Среди выбранных сотрудников нет подходящих для выплаты.")
    return ToolOutput(
        _payment_for_llm(ctx, payment), f"Черновик зарплат на {fmt_byn(payment.amount_minor)}",
        ui_event={"type": "confirmation_required", "payment": ser.payment_out(ctx.db, payment, with_token=True).model_dump(mode="json")},
    )


def prepare_savings(ctx: ToolContext, p: SavingsParams) -> ToolOutput:
    _ensure_payment_accounts(ctx)
    payment = service.prepare_savings(
        ctx.db, p.direction, to_minor(p.amount) if p.amount is not None else None, ctx.conversation_id,
    )
    result = _payment_for_llm(ctx, payment)
    if p.direction == "deposit":
        interest = to_minor(from_minor(payment.amount_minor) * Decimal("0.03") * 30 / 365)
        result["interest_example"] = (
            f"Демо-ставка 3% годовых: около {fmt_byn(interest)} за 30 дней. "
            "Это оценка, начисления процентов в симуляции нет."
        )
    return ToolOutput(
        result, f"Черновик перевода между своими счетами на {fmt_byn(payment.amount_minor)}",
        ui_event={"type": "confirmation_required", "payment": ser.payment_out(ctx.db, payment, with_token=True).model_dump(mode="json")},
    )


def annual_report(ctx: ToolContext, p: YearReportParams) -> ToolOutput:
    start, end = date(p.year, 1, 1), date(p.year + 1, 1, 1)
    entries = [entry for entry in service.ledger_entries(ctx.db) if start <= entry.booked_at.date() < end]
    docs = [doc for doc in doc_service.list_documents(ctx.db, ctx.settings.owner_client_id)
            if start <= doc.created_at.date() < end and doc.status == "Исполнен"]
    revenue = sum(entry.amount_minor for entry in entries if entry.category == Category.REVENUE and not entry.needs_review)
    expenses = sum(entry.amount_minor for entry in entries
                   if entry.category in (Category.EXPENSE, Category.BANK_FEE) and not entry.needs_review)
    returns = sum(entry.amount_minor for entry in entries
                  if entry.category == Category.REFUND_TO_CLIENT and not entry.needs_review)
    return ToolOutput({
        "year": p.year, "transactions": len(entries), "revenue_byn": float(from_minor(revenue)),
        "business_expenses_byn": float(from_minor(expenses)), "refunds_byn": float(from_minor(returns)),
        "business_result_byn": float(from_minor(revenue - expenses - returns)),
        "uncategorized": sum(entry.needs_review for entry in entries),
        "documents": [{"id": doc.id, "number": doc.number, "date": doc.created_at.date().isoformat(),
                       "purpose": doc.attributes.get("PAYMENT_PURPOSE")} for doc in docs],
        "source": "Mock API · история операций и исполненные документы",
        "gap": "Оригиналы договоров в демо-данных отсутствуют. Можно перечислить исполненные платёжные документы.",
    }, f"Отчёт за {p.year}: {len(entries)} операций, {len(docs)} документов")


def build_registry() -> ToolRegistry:
    r = ToolRegistry()
    r.register(Tool("get_balance", "Баланс", "wallet-outline",
                    "Текущие остатки по счетам ИП в BYN. Вызывай перед любым платежом и когда спрашивают про деньги на счёте.",
                    NoParams, get_balance))
    r.register(Tool("list_transactions", "Операции", "list-outline",
                    "Список операций по счёту (свежие первыми) с категорией и причиной категории. "
                    "Поддерживает фильтры по датам, направлению, категории, контрагенту.",
                    ListTransactionsParams, list_transactions))
    r.register(Tool("find_counterparty", "Поиск контрагента", "people-outline",
                    "Нечёткий поиск получателя по названию или УНП. Возвращает кандидатов со score, флаги exact/ambiguous "
                    "и note. Если ambiguous=true или есть похожие названия — уточни у пользователя, кого он имеет в виду. "
                    "Если есть history_match — получатель виден в выписке, но реквизитов нет. Запроси их. "
                    "Без подтверждённого id из matches не вызывай create_payment.",
                    FindCounterpartyParams, find_counterparty))
    r.register(Tool("find_transaction", "Поиск операции", "search-outline",
                     "Находит конкретную операцию по контрагенту, назначению или периоду и возвращает её id и источник. "
                     "Используй, когда пользователь просит повторить/оплатить найденную операцию или уточнить, за что платил.",
                     FindTransactionParams, find_transaction))
    r.register(Tool("prepare_payment_from_transaction", "Платёж по операции", "copy-outline",
                     "Готовит черновик документа и платежа на основе найденной операции (find_transaction). "
                     "Реквизиты берутся из операции, пользователь всё равно подтверждает платёж сам.",
                     PreparePaymentFromTransactionParams, prepare_payment_from_transaction))
    r.register(Tool("create_payment", "Черновик платежа", "create-outline",
                    "Готовит черновик платежа (status=draft). Деньги НЕ списываются: пользователь видит реквизиты, "
                    "сам запрашивает код, вводит его и подписывает платёж в интерфейсе. Перед вызовом: найди получателя "
                    "(find_counterparty) и проверь баланс (get_balance). Если средств не хватает, банк вернёт insufficient_funds. "
                    "Для налога передай tax_period.",
                    CreatePaymentParams, create_payment))
    r.register(Tool("fill_document", "Правка черновика", "create-outline",
                     "Изменяет сумму, назначение или получателя черновика документа по его id. "
                     "Вызывай только до подписания и только по просьбе пользователя.",
                     FillDocumentParams, fill_document))
    r.register(Tool("get_document", "Черновик документа", "document-outline",
                     "Возвращает статус и реквизиты документа по id (EAV-атрибуты).", DocumentIdParams, get_document))
    r.register(Tool("get_payment", "Статус платежа", "receipt-outline",
                    "Статус платежа по номеру: draft, awaiting_otp, executed, cancelled, failed; остаток после.",
                    PaymentIdParams, get_payment))
    r.register(Tool("cancel_payment", "Отмена платежа", "close-circle-outline",
                    "Отменяет платёж, ожидающий подтверждения. Только если пользователь явно попросил отменить.",
                    PaymentIdParams, cancel_payment))
    r.register(Tool("get_tax_summary", "Расчёт налога", "calculator-outline",
                    "Расчёт налога за месяц или квартал: выручка в базе, возвраты, база, ставка, налог, уплачено, к уплате, "
                    "сроки, шаги расчёта (steps) и формула. Используй steps, чтобы объяснить расчёт по шагам.",
                    TaxPeriodParams, get_tax_summary))
    r.register(Tool("get_tax_due", "Ближайший налог", "alarm-outline",
                    "Ближайший неоплаченный налог: период, сумма к уплате, срок, реквизиты инспекции (tax_authority). "
                    "Используй для «оплати налог» и «сколько налога платить».",
                    NoParams, get_tax_due))
    r.register(Tool("forecast_cash", "Финансовый прогноз", "trending-up-outline",
                     "Прогноз остатка на горизонт: остаток и сроки налога — факты; плановые списания и средняя выручка — "
                     "допущения. Обязательно разделяй факты и допущения в ответе и показывай формулу.",
                     ForecastParams, forecast_cash))
    r.register(Tool("demo_api_failure", "Демо ошибки API", "alert-circle-outline",
                     "Только для проверки обработки сбоя: имитирует 500 от банковского API. "
                     "Вызови, если пользователь явно просит показать поведение при ошибке.",
                     DemoFailureParams, demo_api_failure))
    r.register(Tool("prepare_tax_declaration", "Черновик декларации", "document-text-outline",
                    "Создаёт Word-черновик декларации ИП по подоходному налогу. "
                    "Используй, когда пользователь просит составить или получить декларацию "
                    "либо налоговый отчёт для инспекции. Если период не задан, применяется последний завершённый квартал.",
                    DeclarationParams, prepare_tax_declaration))
    r.register(Tool("get_ledger", "Книга учёта", "book-outline",
                    "Книга доходов и расходов за период: строки с категориями, итоги доходов/расходов, доход в базе, "
                    "поступления вне базы, число операций на проверке.",
                    TaxPeriodParams, get_ledger))
    r.register(Tool("classify_transaction", "Классификация", "pricetag-outline",
                    "Показывает категорию операции и причину (учитывается ли в налоговой базе). Для неоднозначных "
                    "операций возвращает кандидатов.",
                    TransactionIdParams, classify_transaction))
    r.register(Tool("suggest_category", "AI-категория", "sparkles-outline",
                    "Предложить категорию для операции с needs_review=true. Применяется автоматически только при высокой "
                    "уверенности; иначе нужно спросить пользователя.",
                    SuggestCategoryParams, suggest_category))
    r.register(Tool("set_transaction_category", "Смена категории", "checkmark-done-outline",
                    "Установить категорию по ответу пользователя и (по умолчанию) запомнить правило для похожих операций. "
                    "Вызывай только после явного ответа пользователя.",
                    SetCategoryParams, set_transaction_category))
    r.register(Tool("list_invoices", "Неоплаченные счета", "documents-outline",
                    "Список неоплаченных входящих счетов за указанные даты, включая суммы и получателей.",
                    InvoicePeriodParams, list_invoices))
    r.register(Tool("prepare_batch", "Пакет счетов", "albums-outline",
                    "Черновик пакета неоплаченных счетов за период. Передавай названия или УНП всех исключений. "
                    "Готовит одну карточку с одной подписью, без списания.", BatchParams, prepare_batch))
    r.register(Tool("prepare_salary_batch", "Черновик зарплат", "documents-outline",
                    "Готовит обычные зарплаты всем сотрудникам без выплаты в текущем месяце. "
                    "Передай все названные исключения. Если имя исключённого неясно, сначала уточни его.",
                    SalaryBatchParams, prepare_salary_batch))
    r.register(Tool("prepare_savings", "Перевод накоплений", "wallet-outline",
                    "Черновик перевода: deposit — с текущего на накопительный, withdraw — обратно с указанной суммой. "
                    "При deposit без суммы рассчитывает свободный остаток. Всегда требует подпись в интерфейсе.",
                    SavingsParams, prepare_savings))
    r.register(Tool("annual_report", "Отчёт по операциям", "document-text-outline",
                    "Отчёт за год для проверки банка: операции, доходы и расходы бизнеса, исполненные документы, пробелы.",
                    YearReportParams, annual_report))
    return r


REGISTRY = build_registry()
