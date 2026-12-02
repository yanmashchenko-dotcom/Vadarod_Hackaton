"""REST-роутер имитации банковского API (/bank/...)."""
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..errors import DemoApiFailure
from ..schemas import (
    BalanceOut,
    ForecastOut,
    CategoryOut,
    CategoryUpdate,
    CategoryUpdateOut,
    ConfirmIn,
    CounterpartyMatch,
    CounterpartyOut,
    CounterpartySearchOut,
    DraftToken,
    InvoiceOut,
    LedgerOut,
    OtpSentOut,
    PaymentCreate,
    PaymentCreatedOut,
    PaymentOut,
    TaxReserveSuggestion,
    TaxSummaryOut,
    TransactionOut,
    TransactionPage,
)
from ..services import forecast as forecast_service
from ..services.classification import CATEGORIES
from ..services.money import to_minor
from . import serializers as ser
from . import service

router = APIRouter(prefix="/bank", tags=["mock-bank"])


@router.get("/account", response_model=BalanceOut, summary="Счета и баланс")
def get_account(db: Session = Depends(get_db)) -> BalanceOut:
    accs = service.accounts(db)
    primary = service.primary_account(db)
    return BalanceOut(
        accounts=[ser.account_out(a) for a in accs],
        primary=ser.account_out(primary),
        total=ser.byn(sum(a.balance_minor for a in accs)),
        as_of=datetime.now(),
    )


@router.get("/transactions", response_model=TransactionPage, summary="Операции по счёту")
def get_transactions(
    limit: int = Query(20, ge=1, le=200),
    offset: int = Query(0, ge=0),
    date_from: date | None = None,
    date_to: date | None = None,
    direction: Literal["in", "out"] | None = None,
    category: str | None = None,
    needs_review: bool | None = None,
    counterparty_id: int | None = None,
    account_id: int | None = None,
    db: Session = Depends(get_db),
) -> TransactionPage:
    items, total = service.list_transactions(
        db, limit=limit, offset=offset, date_from=date_from, date_to=date_to, direction=direction,
        category=category, needs_review=needs_review, counterparty_id=counterparty_id,
        account_id=account_id,
    )
    return TransactionPage(items=[ser.transaction_out(t) for t in items], total=total)


@router.get("/transactions/{tx_id}", response_model=TransactionOut)
def get_transaction(tx_id: int, db: Session = Depends(get_db)) -> TransactionOut:
    return ser.transaction_out(service.get_transaction(db, tx_id))


@router.patch("/transactions/{tx_id}/category", response_model=CategoryUpdateOut, summary="Ручная смена категории")
def update_category(tx_id: int, body: CategoryUpdate, db: Session = Depends(get_db)) -> CategoryUpdateOut:
    tx, created, reclassified = service.set_category(
        db, tx_id, body.category, actor="user", remember=body.remember, remember_by=body.remember_by,
        keyword=body.keyword,
    )
    return CategoryUpdateOut(transaction=ser.transaction_out(tx), rule_created=created, reclassified_ids=reclassified)


@router.get("/categories", response_model=list[CategoryOut], summary="Справочник категорий")
def get_categories() -> list[CategoryOut]:
    return [CategoryOut(id=c.value, title=i.title, direction=i.direction, tax_effect=i.tax_effect, base_note=i.base_note)
            for c, i in CATEGORIES.items()]


@router.get("/counterparties", response_model=list[CounterpartyOut] | CounterpartySearchOut, summary="Контрагенты / поиск")
def get_counterparties(q: str | None = None, db: Session = Depends(get_db)):
    if not q:
        return [ser.counterparty_out(c) for c in service.counterparties(db)]
    result, by_id = service.search_counterparties(db, q)
    return CounterpartySearchOut(
        query=q,
        matches=[CounterpartyMatch(**ser.counterparty_out(by_id[m.id]).model_dump(), score=m.score) for m in result.matches],
        exact=result.exact, ambiguous=result.ambiguous, note=result.note,
    )


@router.post("/payments", response_model=PaymentCreatedOut, status_code=201,
             summary="Подготовить черновик платежа (деньги не списываются)")
def create_payment(body: PaymentCreate, db: Session = Depends(get_db)) -> PaymentCreatedOut:
    p = service.create_payment(
        db, counterparty_id=body.counterparty_id, amount_minor=to_minor(body.amount), purpose=body.purpose,
        tax_period=body.tax_period, account_id=body.account_id, initiated_by="user",
    )
    return ser.payment_out(db, p, with_token=True)


@router.get("/payments/{payment_id}", response_model=PaymentOut)
def get_payment(payment_id: int, db: Session = Depends(get_db)) -> PaymentOut:
    return ser.payment_out(db, service.get_payment(db, payment_id))


@router.post("/payments/{payment_id}/send-code", response_model=OtpSentOut,
             summary="Отправить код подтверждения в Telegram/на почту (код не возвращается)")
def send_payment_code(payment_id: int, conversation_id: str | None = None,
                      db: Session = Depends(get_db)) -> OtpSentOut:
    return OtpSentOut(**service.send_payment_code(db, payment_id, conversation_id))


@router.post("/payments/{payment_id}/confirm", response_model=PaymentOut, summary="Подписать кодом и исполнить платёж")
def confirm_payment(payment_id: int, body: ConfirmIn, conversation_id: str | None = None,
                    db: Session = Depends(get_db)) -> PaymentOut:
    return ser.payment_out(db, service.confirm_payment(db, payment_id, body.token, body.otp, conversation_id))


@router.post("/payments/{payment_id}/cancel", response_model=PaymentOut, summary="Отменить черновик платежа")
def cancel_payment(payment_id: int, conversation_id: str | None = None, db: Session = Depends(get_db)) -> PaymentOut:
    return ser.payment_out(db, service.cancel_payment(db, payment_id, actor="user", conversation_id=conversation_id))


@router.post("/payments/{payment_id}/partial", response_model=PaymentCreatedOut)
def choose_partial(payment_id: int, body: DraftToken, conversation_id: str | None = None,
                   db: Session = Depends(get_db)) -> PaymentCreatedOut:
    return ser.payment_out(db, service.prepare_partial_payment(db, payment_id, body.token, conversation_id),
                           with_token=True)


@router.get("/invoices", response_model=list[InvoiceOut])
def invoices(date_from: date, date_to: date, db: Session = Depends(get_db)) -> list[InvoiceOut]:
    return [ser.invoice_out(row) for row in service.unpaid_invoices(db, date_from, date_to)]


@router.get("/tax-reserve", response_model=list[TaxReserveSuggestion])
def tax_reserve_suggestions(db: Session = Depends(get_db)) -> list[dict]:
    return service.tax_reserve_suggestions(db)


@router.post("/tax-reserve/{transaction_id}/draft", response_model=PaymentCreatedOut)
def tax_reserve_draft(transaction_id: int, db: Session = Depends(get_db)) -> PaymentCreatedOut:
    return ser.payment_out(db, service.prepare_tax_reserve(db, transaction_id), with_token=True)


@router.get("/taxes/due", response_model=TaxSummaryOut, summary="Ближайший налог к уплате")
def get_tax_due(db: Session = Depends(get_db)) -> TaxSummaryOut:
    return ser.tax_out(service.tax_due(db))


@router.get("/taxes/summary", response_model=TaxSummaryOut, summary="Расчёт налога за период")
def get_tax_summary(period: str = Query(..., examples=["2026-11", "2026-Q4"]), db: Session = Depends(get_db)) -> TaxSummaryOut:
    return ser.tax_out(service.tax_summary(db, period))


@router.get("/ledger", response_model=LedgerOut, summary="Книга доходов и расходов")
def get_ledger(period: str = Query(..., examples=["2026-11"]), db: Session = Depends(get_db)) -> LedgerOut:
    return ser.ledger_out(service.ledger(db, period))


@router.get("/forecast", response_model=ForecastOut, summary="Финансовый прогноз на горизонт")
def get_forecast(horizon_days: int = Query(30, ge=1, le=180), db: Session = Depends(get_db)) -> ForecastOut:
    return ForecastOut(**forecast_service.forecast(db, horizon_days))


@router.get("/demo/fail", summary="Демо: банковский API вернул 500")
def demo_fail() -> dict:
    raise DemoApiFailure(
        "Банковский API временно недоступен. Попробуйте позже или посмотрите последние операции по счёту."
    )
