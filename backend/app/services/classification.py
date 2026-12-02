"""Классификация операций для налогового учёта.

Только детерминированные правила, без LLM. Если правила не дают уверенного
ответа, операция помечается needs_review — тогда LLM может *предложить*
категорию (см. tools.classify), а пользователь подтверждает.
"""
from dataclasses import dataclass, field
from enum import StrEnum


class Category(StrEnum):
    REVENUE = "revenue"
    REFUND_TO_CLIENT = "refund_to_client"
    SUPPLIER_REFUND = "supplier_refund"
    OWN_TRANSFER = "own_transfer"
    OWN_FUNDS = "own_funds"
    LOAN = "loan"
    EXPENSE = "expense"
    TAX = "tax"
    BANK_FEE = "bank_fee"
    PERSONAL_WITHDRAWAL = "personal_withdrawal"


@dataclass(frozen=True)
class CategoryInfo:
    title: str
    direction: str  # in | out | any
    tax_effect: int  # +1 увеличивает базу, -1 уменьшает, 0 не влияет
    base_note: str


CATEGORIES: dict[Category, CategoryInfo] = {
    Category.REVENUE: CategoryInfo("Выручка", "in", +1, "в налоговую базу: поступление от клиента"),
    Category.REFUND_TO_CLIENT: CategoryInfo(
        "Возврат покупателю", "out", -1, "уменьшает налоговую базу: возврат ранее полученной выручки"
    ),
    Category.SUPPLIER_REFUND: CategoryInfo(
        "Возврат от поставщика", "in", 0, "не в базе: это возврат ваших же денег, а не доход"
    ),
    Category.OWN_TRANSFER: CategoryInfo(
        "Перевод между своими счетами", "any", 0, "не в базе: деньги переместились между вашими счетами"
    ),
    Category.OWN_FUNDS: CategoryInfo(
        "Пополнение собственными средствами", "in", 0, "не в базе: это ваши личные деньги, а не доход"
    ),
    Category.LOAN: CategoryInfo("Займ / кредит", "any", 0, "не в базе: заёмные средства не являются доходом"),
    Category.EXPENSE: CategoryInfo(
        "Расход на бизнес", "out", 0, "в книге расходов; на базу УСН (с доходов) не влияет"
    ),
    Category.TAX: CategoryInfo("Налоги и сборы", "out", 0, "не в базе: уплата налога"),
    Category.BANK_FEE: CategoryInfo("Комиссия банка", "out", 0, "в книге расходов; на базу УСН не влияет"),
    Category.PERSONAL_WITHDRAWAL: CategoryInfo(
        "Вывод на личные нужды", "out", 0, "не в базе: перевод себе, не расход бизнеса"
    ),
}


@dataclass(frozen=True)
class TxFacts:
    """Всё, что нужно правилам знать об операции."""

    direction: str
    purpose: str
    counterparty_id: int | None = None
    counterparty_name: str = ""
    counterparty_kind: str | None = None  # client | supplier | tax_authority | own | individual


@dataclass(frozen=True)
class UserRule:
    match_type: str  # counterparty | keyword
    value: str
    category: Category


@dataclass
class ClassificationResult:
    category: Category | None
    source: str  # rule | user_rule | none
    reason: str
    confidence: float
    needs_review: bool
    candidates: list[Category] = field(default_factory=list)

    @property
    def tax_effect(self) -> int:
        return CATEGORIES[self.category].tax_effect if self.category else 0


def _has(text: str, *words: str) -> bool:
    return any(w in text for w in words)


def _result(category: Category, reason: str, source: str = "rule", confidence: float = 1.0) -> ClassificationResult:
    note = CATEGORIES[category].base_note
    return ClassificationResult(category, source, f"{reason}; {note}", confidence, needs_review=False)


def classify(tx: TxFacts, user_rules: list[UserRule] | None = None) -> ClassificationResult:
    p = tx.purpose.lower().replace("ё", "е")

    # 1. Правила пользователя важнее встроенных.
    for rule in user_rules or []:
        if rule.match_type == "counterparty" and tx.counterparty_id is not None and str(tx.counterparty_id) == rule.value:
            return _result(rule.category, f"ваше правило для контрагента «{tx.counterparty_name}»", "user_rule")
        if rule.match_type == "keyword" and rule.value.lower() in p:
            return _result(rule.category, f"ваше правило: назначение содержит «{rule.value}»", "user_rule")

    # 2. Свои счета и личные деньги владельца.
    if tx.counterparty_kind == "own" or _has(p, "между своими счетами", "на свой счет", "с своего счета", "со своего счета"):
        if tx.direction == "in" and _has(p, "собственн", "личн"):
            return _result(Category.OWN_FUNDS, "пополнение счёта собственными средствами владельца")
        if tx.direction == "out" and _has(p, "личн", "на карту", "личные нужды"):
            return _result(Category.PERSONAL_WITHDRAWAL, "перевод владельцу на личную карту")
        return _result(Category.OWN_TRANSFER, "получатель/отправитель — ваш собственный счёт")
    if tx.direction == "in" and _has(p, "собственных средств", "собственные средства", "взнос владельца"):
        return _result(Category.OWN_FUNDS, "назначение указывает на собственные средства")

    # 3. Налоги, комиссии, займы.
    if tx.counterparty_kind == "tax_authority" or (tx.direction == "out" and _has(p, "налог", "усн", "мнс")):
        return _result(Category.TAX, "платёж в налоговую инспекцию")
    if _has(p, "комиссия банка", "комиссия за", "абонентская плата", "обслуживание счета"):
        return _result(Category.BANK_FEE, "комиссия банка за обслуживание")
    if _has(p, "займ", "заем", "кредит"):
        return _result(Category.LOAN, "назначение указывает на заём/кредит")

    # 4. Возвраты.
    if _has(p, "возврат"):
        if tx.direction == "in":
            return _result(Category.SUPPLIER_REFUND, "входящий возврат от контрагента")
        return _result(Category.REFUND_TO_CLIENT, "исходящий возврат покупателю")

    # 5. Явно отмеченные личные покупки и обычные расходы.
    if tx.direction == "out" and _has(p, "личная покупка", "личные расходы", "для личных нужд"):
        return _result(Category.PERSONAL_WITHDRAWAL, "покупка явно отмечена как личная")
    if tx.direction == "in" and tx.counterparty_kind == "client" and _has(
        p, "оплата", "услуг", "договор", "счет", "работ", "акт", "предоплата"
    ):
        return _result(Category.REVENUE, f"оплата от клиента «{tx.counterparty_name}» по назначению «{tx.purpose}»")
    if tx.direction == "out" and tx.counterparty_kind == "employee" and _has(p, "заработная плата"):
        return _result(Category.EXPENSE, "выплата зарплаты сотруднику")
    if tx.direction == "out" and tx.counterparty_kind == "supplier":
        return _result(Category.EXPENSE, f"оплата поставщику «{tx.counterparty_name}»")

    # 6. Не удалось определить — нужна проверка.
    candidates = (
        [Category.REVENUE, Category.OWN_FUNDS, Category.LOAN, Category.SUPPLIER_REFUND]
        if tx.direction == "in"
        else [Category.EXPENSE, Category.PERSONAL_WITHDRAWAL, Category.REFUND_TO_CLIENT]
    )
    return ClassificationResult(
        category=None,
        source="none",
        reason="правила не дали однозначного ответа: назначение платежа неоднозначное",
        confidence=0.0,
        needs_review=True,
        candidates=candidates,
    )
