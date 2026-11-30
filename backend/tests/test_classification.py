import pytest

from app.services.classification import CATEGORIES, Category, TxFacts, UserRule, classify


@pytest.mark.parametrize(
    ("facts", "expected", "effect"),
    [
        (TxFacts("in", "Оплата по договору №12 за разработку", 3, "ООО «ТехноСфера»", "client"), Category.REVENUE, 1),
        (TxFacts("in", "Возврат ошибочно перечисленных средств", 2, "ООО «Ромашка-Плюс»", "supplier"), Category.SUPPLIER_REFUND, 0),
        (TxFacts("out", "Возврат предоплаты по договору №5", 3, "ООО «ТехноСфера»", "client"), Category.REFUND_TO_CLIENT, -1),
        (TxFacts("out", "Перевод между своими счетами", None, "Накопительный счёт", None), Category.OWN_TRANSFER, 0),
        (TxFacts("in", "Пополнение счёта собственными средствами", 8, "Личная карта", "own"), Category.OWN_FUNDS, 0),
        (TxFacts("out", "Перевод на личную карту владельца", 8, "Личная карта", "own"), Category.PERSONAL_WITHDRAWAL, 0),
        (TxFacts("out", "Налог при УСН за октябрь 2026", 7, "Инспекция МНС", "tax_authority"), Category.TAX, 0),
        (TxFacts("out", "Комиссия банка за обслуживание счета"), Category.BANK_FEE, 0),
        (TxFacts("in", "Получение займа по договору №1", None, "ООО «Займ»", None), Category.LOAN, 0),
        (TxFacts("out", "Оплата за услуги по счёту-фактуре", 1, "ООО «Ромашка»", "supplier"), Category.EXPENSE, 0),
    ],
)
def test_rules(facts, expected, effect):
    result = classify(facts)
    assert result.category == expected
    assert result.tax_effect == effect
    assert not result.needs_review
    assert CATEGORIES[expected].base_note in result.reason  # у каждой операции есть причина категории


@pytest.mark.parametrize(
    "facts",
    [
        TxFacts("in", "Перевод по номеру телефона", None, "Петров И.В.", None),
        TxFacts("in", "Зачисление средств", None, "ООО «Неизвестная компания»", None),
    ],
)
def test_ambiguous_needs_review(facts):
    result = classify(facts)
    assert result.category is None
    assert result.needs_review
    assert result.confidence == 0
    assert Category.REVENUE in result.candidates


def test_user_rule_by_counterparty_wins():
    facts = TxFacts("in", "Перевод по номеру телефона", 42, "Петров И.В.", "individual")
    result = classify(facts, [UserRule("counterparty", "42", Category.REVENUE)])
    assert result.category == Category.REVENUE
    assert result.source == "user_rule"
    assert "ваше правило" in result.reason


def test_user_rule_by_keyword():
    facts = TxFacts("in", "Зачисление средств по реестру", None, "Кто-то", None)
    result = classify(facts, [UserRule("keyword", "по реестру", Category.OWN_FUNDS)])
    assert result.category == Category.OWN_FUNDS


def test_income_from_unknown_client_is_not_auto_revenue():
    # Нельзя молча увеличивать базу по неизвестному отправителю
    result = classify(TxFacts("in", "Оплата", None, "Неизвестный", None))
    assert result.needs_review
