"""Инструменты агента — тонкие обёртки над сервисом mock bank.

Описания подробные: по ним LLM решает, какой инструмент вызвать и в каком порядке.
ВАЖНО: инструмента подтверждения платежа здесь нет и быть не должно. Токен
подтверждения уходит только в UI (ui_event), в данные для LLM он не попадает.
"""
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..mock_bank import serializers as ser
from ..mock_bank import service
from ..services.classification import CATEGORIES, Category, classify
from ..services.money import fmt_byn, to_minor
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
    }


def _payment_for_llm(ctx: ToolContext, p) -> dict:
    data = ser.payment_out(ctx.db, p).model_dump(mode="json")
    data.pop("confirm_token", None)  # на всякий случай: токен никогда не уходит в LLM
    return data


# ---------- get_balance ----------

class NoParams(_Params):
    pass


def get_balance(ctx: ToolContext, _: NoParams) -> ToolOutput:
    accs = service.accounts(ctx.db)
    primary = service.primary_account(ctx.db)
    return ToolOutput(
        {"primary_account": ser.account_out(primary).model_dump(), "accounts": [ser.account_out(a).model_dump() for a in accs],
         "currency": "BYN"},
        f"Баланс основного счёта: {fmt_byn(primary.balance_minor)}",
    )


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


def find_counterparty(ctx: ToolContext, p: FindCounterpartyParams) -> ToolOutput:
    result, by_id = service.search_counterparties(ctx.db, p.query)
    matches = [{**ser.counterparty_out(by_id[m.id]).model_dump(), "score": m.score} for m in result.matches]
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
    counterparty_id: int = Field(description="id получателя из find_counterparty")
    amount: Decimal = Field(gt=0, le=Decimal("1000000"), description="Сумма в BYN, например 1200 или 1200.50")
    purpose: str = Field(min_length=3, max_length=210, description="Назначение платежа на русском")
    tax_period: str | None = Field(None, pattern=r"^\d{4}-(\d{2}|Q[1-4])$",
                                   description="Только для уплаты налога: период ГГГГ-ММ или ГГГГ-QN")


def create_payment(ctx: ToolContext, p: CreatePaymentParams) -> ToolOutput:
    payment = service.create_payment(
        ctx.db, counterparty_id=p.counterparty_id, amount_minor=to_minor(p.amount), purpose=p.purpose,
        tax_period=p.tax_period, initiated_by="agent", conversation_id=ctx.conversation_id,
    )
    data = _payment_for_llm(ctx, payment)
    data["next_step"] = ("Платёж НЕ исполнен. Пользователь видит карточку и сам нажмёт «Подтвердить» или «Отменить». "
                         "Не утверждай, что деньги списаны.")
    ui = ser.payment_out(ctx.db, payment, with_token=True).model_dump(mode="json")
    return ToolOutput(data, f"Платёж #{payment.id} на {fmt_byn(payment.amount_minor)} ждёт подтверждения",
                      ui_event={"type": "confirmation_required", "payment": ui})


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
                    "Если ничего не найдено — сообщи, что получатель неизвестен, и не создавай платёж.",
                    FindCounterpartyParams, find_counterparty))
    r.register(Tool("create_payment", "Создание платежа", "create-outline",
                    "Создаёт платёж в статусе pending_confirmation. Деньги НЕ списываются: пользователь подтверждает платёж "
                    "сам кнопкой в интерфейсе. Перед вызовом: найди получателя (find_counterparty) и проверь баланс "
                    "(get_balance). Если средств не хватает, банк вернёт insufficient_funds — объясни пользователю. "
                    "Для налога передай tax_period.",
                    CreatePaymentParams, create_payment))
    r.register(Tool("get_payment", "Статус платежа", "receipt-outline",
                    "Статус платежа по номеру: pending_confirmation, executed, cancelled, failed; остаток после.",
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
    return r


REGISTRY = build_registry()
