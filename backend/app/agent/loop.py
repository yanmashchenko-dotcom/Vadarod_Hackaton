"""Цикл агента: LLM ↔ инструменты, с потоком событий для UI.

События (NDJSON, одна строка — одно событие):
  run_started        {run_id, conversation_id}
  text_delta         {text}
  tool_call          {id, name, title, icon, input}
  tool_result        {id, name, ok, summary, output, duration_ms}
  confirmation_required {payment, document} — карточка черновика (с токеном, только для UI)
  draft_updated      {document}     — агент изменил реквизиты черновика
  data_changed       {scope}        — UI стоит обновить вкладки
  error              {message, retryable}
  done               {text, steps}
"""
import asyncio
import json
import re
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select

from .. import audit, clock
from ..config import Settings
from ..db import SessionLocal

from ..models import Transaction
from ..mock_bank.search import normalize
from ..mock_bank import serializers, service
from ..services.money import fmt_byn, from_minor, to_minor
from ..services import payroll, supplier_risk
from ..errors import BankError
from ..integration.factory import get_provider
from ..tools.bank_tools import CreatePaymentParams
from ..tools.registry import ToolContext, ToolRegistry, ToolResult
from .intent import classify_intent
from .llm import LLMError, LLMProvider, TextDelta, TurnComplete
from .prompts import build_system_prompt

MAX_TOOL_OUTPUT_CHARS = 12000

PROGRAMMING_REQUEST = re.compile(
    r"^\s*(?:пожалуйста[,\s]+)?"
    r"(?:напиши(?:те)?|реализуй(?:те)?|сгенерируй(?:те)?|write|implement|generate)\s+"
    r"(?:(?:мне|пример|пожалуйста|a|an|the)\s+)*"
    r"(?:код\b(?!\s+(?:подтверждения|платежа|платежей|банка|валюты|операции|ошибки|доступа|из|для\s+входа)\b)"
    r"|(?:скрипт|программу|алгоритм|script|program|code|algorithm)\b"
    r"|(?:тернарн\w*|бинарн\w*|двоичн\w*)\s+поиск\b"
    r"|(?:ternary|binary)\s+search\b)",
    re.IGNORECASE,
)


@dataclass
class PendingRecipient:
    amount: str
    purpose: str
    bank_name: str | None
    candidates: list[tuple[int, str, str]]


def recipient_choice(reply: str, name: str, unp: str = "") -> bool:
    reply_words = re.findall(r"\w+", reply.casefold())
    if reply_words == re.findall(r"\w+", name.casefold()):
        return True
    if unp and reply_words in ([unp], ["унп", unp]):
        return True

    words = normalize(name).split()
    if not words:
        return False
    last = words[-1]
    aliases = {normalize(name), last, last + "у", name.split()[0].casefold()}
    if last.endswith("а"):
        aliases.add(last[:-1] + "е")
    return " ".join(reply_words) in aliases


@dataclass
class PendingSalaryRecipient:
    employees: list[payroll.Employee]
    amount: int | None


@dataclass
class PendingSupplierPayment:
    args: dict[str, Any]
    warning: str


@dataclass
class Conversation:
    id: str
    messages: list[dict[str, Any]] = field(default_factory=list)
    pending_recipient: PendingRecipient | None = None
    pending_salary: payroll.PendingSalary | None = None
    pending_salary_recipient: PendingSalaryRecipient | None = None
    pending_supplier_payment: PendingSupplierPayment | None = None
    offered_unpaid_salaries: bool = False
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class ConversationStore:
    """Хранилище диалогов в памяти процесса (для прототипа достаточно)."""

    def __init__(self, max_conversations: int = 200) -> None:
        self._items: dict[str, Conversation] = {}
        self._max = max_conversations

    def get_or_create(self, conversation_id: str | None) -> Conversation:
        if conversation_id and conversation_id in self._items:
            return self._items[conversation_id]
        if len(self._items) >= self._max:
            self._items.pop(next(iter(self._items)))
        conv = Conversation(conversation_id or uuid.uuid4().hex)
        self._items[conv.id] = conv
        return conv


def _truncate(data: dict[str, Any]) -> str:
    text = json.dumps(data, ensure_ascii=False, default=str)
    return text if len(text) <= MAX_TOOL_OUTPUT_CHARS else text[:MAX_TOOL_OUTPUT_CHARS] + "…(обрезано)"


def describe_ui_event(event: dict[str, Any]) -> str:
    """Событие из интерфейса (нажатие кнопки) → текст для агента. Статус берём из банка, а не со слов клиента."""
    with SessionLocal() as db:
        payment = service.get_payment(db, int(event["payment_id"]))
        account = service.get_account(db, payment.account_id)
        status = payment.status
        balance = fmt_byn(account.balance_minor)
    action = {"payment_confirmed": "нажал «Подтвердить»", "payment_cancelled": "нажал «Отменить»"}[event["type"]]
    return (f"[Событие интерфейса] Пользователь {action} для платежа #{payment.id}. Текущий статус в банке: {status}. "
            f"Остаток основного счёта: {balance}. Сообщи итог коротко; при необходимости проверь через get_payment.")


def clarify_history_recipient(db, text: str, previous: list[dict], conv: Conversation) -> str | None:
    transfer = re.search(r"\b(переведи|перевести|перешли|отправь|скинь|оплати)\b", text, re.I)
    previous_question = previous[-1].get("content") if previous else None
    choosing = isinstance(previous_question, str) and previous_question.startswith("Кого ты имеешь в виду?")
    if not transfer and not choosing:
        return None

    # Сравниваем названия организаций, а не поля «обслуживающий банк».
    history = db.scalars(select(Transaction.counterparty_name).where(
        Transaction.counterparty_id.is_(None)
    ).distinct())
    message = normalize(text)
    for name in history:
        words = normalize(name).split()
        if len(words) < 2:
            continue
        lead = words[0]
        if len(lead) < 4:
            continue
        forms = re.escape(lead[:-1]) + "[аеуыой]" if lead.endswith("а") else re.escape(lead)
        if not re.search(r"\b" + forms + r"\b", message):
            if not (choosing and name in previous_question and words[-1] == "банк"
                    and re.fullmatch(r"(?:да[, ]+)?банк[уа]?", message)):
                continue
        candidates = [cp for cp in service.counterparties(db) if normalize(cp.name).split()[:1] == [lead]]
        if not candidates or any(normalize(cp.name) == normalize(name) for cp in candidates):
            continue
        if re.search(r"\b" + forms + r"\s+" + re.escape(" ".join(words[1:])) + r"(?:у|а)?\b", message) or (
            choosing and words[-1] == "банк" and re.fullmatch(r"банк[уа]?", message)
        ):
            return f"{name} есть в выписке. Для перевода нужны УНП и IBAN банка: в строках комиссии этих реквизитов нет."
        for cp in candidates:
            full = re.sub(r"[^\w]+", " ", cp.name.casefold()).strip()
            literal = re.sub(r"[^\w]+", " ", text.casefold()).strip()
            named = normalize(cp.name)
            if (re.search(r"\b" + re.escape(full) + r"\b", literal)
                    or (len(named.split()) > 1 and re.search(r"\b" + re.escape(named) + r"\b", message))
                    or re.search(r"\b" + re.escape(cp.unp) + r"\b", message)):
                return None
        command = re.fullmatch(
            r'(?:переведи|отправь|перешли|скинь|оплати)\s+(?:теперь\s+)?'
            r'(\d+(?:[.,]\d{1,2})?)\s*(?:byn|бун|рублей|рубля|рубль|руб)?\s+'
            r'(?:на\s+сч[её]т\s+)?' + forms +
            r'(?:\s+(?:с подписью|с назначением)\s+["«]([^"»]+)["»])?[.!]?',
            text.strip(), re.I,
        )
        if command:
            conv.pending_recipient = PendingRecipient(
                command[1].replace(",", "."), command[2] or "Перевод средств", name,
                [(cp.id, cp.name, cp.unp) for cp in candidates],
            )
        options = [f"• {cp.name} — УНП {cp.unp}" for cp in candidates]
        options.append(f"• {name} — из выписки, реквизиты для перевода отсутствуют")
        return "Кого ты имеешь в виду? Выбери получателя по полному названию или УНП.\n" + "\n".join(options)
    return None


class AgentRunner:
    def __init__(self, provider: LLMProvider, registry: ToolRegistry, settings: Settings,
                 store: ConversationStore | None = None, *, route_requests: bool = False) -> None:
        self.provider = provider
        self.registry = registry
        self.settings = settings
        self.store = store or ConversationStore()
        self.route_requests = route_requests

    def _execute_tool(self, conv: Conversation, ctx: ToolContext, name: str, args: dict[str, Any]) -> ToolResult:
        if name == "create_payment":
            try:
                payment = CreatePaymentParams.model_validate(args)
            except ValidationError:
                return self.registry.execute(ctx, name, args)
            warning = supplier_risk.first_payment_warning(ctx.db, payment.counterparty_id)
            if warning:
                text = (f"Это первый перевод этому поставщику. По демореестру риск повышен. {warning} "
                        f"Подготовить перевод на {fmt_byn(to_minor(payment.amount))}? Ответь «да» или «нет».")
                conv.pending_supplier_payment = PendingSupplierPayment(payment.model_dump(mode="json"), text)
                return ToolResult(name, True, {"supplier_confirmation_required": True}, text, 0)
        return self.registry.execute(ctx, name, args)

    async def run(self, user_text: str, conversation_id: str | None = None, *, from_ui: bool = False) -> AsyncIterator[dict[str, Any]]:
        conv = self.store.get_or_create(conversation_id)
        async with conv.lock:
            async for ev in self._run_locked(conv, user_text, from_ui=from_ui):
                yield ev

    async def _run_locked(self, conv: Conversation, user_text: str, *, from_ui: bool) -> AsyncIterator[dict[str, Any]]:
        run_id = uuid.uuid4().hex[:12]
        yield {"type": "run_started", "run_id": run_id, "conversation_id": conv.id}
        today = clock.today()
        system = build_system_prompt(self.settings.owner_name, today)
        tools = self.registry.schemas()
        history_len = len(conv.messages)
        offered_unpaid_salaries = conv.offered_unpaid_salaries
        conv.offered_unpaid_salaries = False
        conv.messages.append({"role": "user", "content": user_text})
        steps: list[dict[str, Any]] = []
        texts: list[str] = []

        with SessionLocal() as db:
            audit.log(db, actor="user", action="agent.request", summary=user_text[:300], conversation_id=conv.id)
            db.commit()
            if PROGRAMMING_REQUEST.match(user_text):
                text = "Я могу помочь со счетами, переводами, контрагентами и налогами ИП. Что нужно по банку?"
                conv.messages.append({"role": "assistant", "content": text})
                yield {"type": "done", "text": text, "steps": [], "conversation_id": conv.id}
                return
            intent = "bank"
            if self.route_requests and not from_ui:
                try:
                    intent = await classify_intent(
                        self.provider, user_text, conv.messages[:history_len],
                        awaiting_supplier=conv.pending_supplier_payment is not None,
                    )
                except LLMError as error:
                    del conv.messages[history_len:]
                    yield {"type": "error", "message": error.message, "retryable": error.retryable}
                    return
                replies = {
                    "smalltalk": "Я на связи. Могу помочь со счетами, платежами и финансами ИП.",
                    "outside": "Могу помочь с банковскими операциями, налогами и финансами ИП.",
                    "unclear": "Уточни, пожалуйста, что нужно сделать или о чём хочешь узнать.",
                }
                if intent in replies:
                    conv.offered_unpaid_salaries = offered_unpaid_salaries
                    del conv.messages[history_len:]
                    yield {"type": "done", "text": replies[intent], "steps": [], "conversation_id": conv.id}
                    return

            if intent != "salary_batch":
                tools = [tool for tool in tools if tool["name"] != "prepare_salary_batch"]

            ctx = ToolContext(db=db, settings=self.settings, conversation_id=conv.id,
                              bank=get_provider(self.settings))
            date_question = user_text.strip().casefold().rstrip("?! .")
            if pending_supplier := conv.pending_supplier_payment:
                if intent == "approve_supplier" or date_question in {"да", "да, продолжай", "подтверждаю"}:
                    conv.pending_supplier_payment = None
                    result = self.registry.execute(ctx, "create_payment", pending_supplier.args)
                    text = result.summary
                    if result.ok and result.ui_event:
                        yield result.ui_event
                        if not result.data.get("risk"):
                            text += ". Проверь реквизиты в карточке."
                elif intent == "decline_supplier" or date_question in {"нет", "нет, отмена", "отмени", "отмена"}:
                    conv.pending_supplier_payment = None
                    text = "Хорошо, перевод отменён. Черновик не создан."
                else:
                    text = pending_supplier.warning
                conv.messages.append({"role": "assistant", "content": text})
                yield {"type": "done", "text": text, "steps": [], "conversation_id": conv.id}
                return
            if re.fullmatch(r"(?:какой (?:сейчас |сегодня )?год(?: сейчас)?|какая (?:сейчас |сегодня )?дата|какое сегодня число)", date_question):
                text = f"Сегодня {today:%d.%m.%Y}."
                conv.messages.append({"role": "assistant", "content": text})
                yield {"type": "done", "text": text, "steps": [], "conversation_id": conv.id}
                return
            balance_question = " ".join(date_question.replace("ё", "е").split())
            if intent == "balance" or re.fullmatch(
                r"(?:пожалуйста,? )?(?:(?:покажи(?:те)?|выведи|проверь|посмотри|скажи) )?"
                r"(?:мои счета|список моих счетов|(?:текущий )?баланс(?: моих счетов| на счетах| на счете)?|"
                r"остат(?:ки|ок)(?: по счетам| на счетах| на счете)?|сколько (?:у меня )?"
                r"(?:денег|средств)(?: у меня)?(?: на (?:моих )?(?:счетах|счете))?|"
                r"сколько (?:у меня )?на (?:счетах|счете)|какой (?:у меня )?баланс(?: на счете)?)"
                r"(?: ип)?(?:,? пожалуйста)?",
                balance_question,
            ):
                name = "get_balance"
                title, icon = self.registry.meta(name)
                call = {"id": uuid.uuid4().hex, "name": name, "title": title, "icon": icon, "input": {}}
                yield {"type": "tool_call", **call}
                result = self.registry.execute(ctx, name, {})
                step = {**call, "ok": result.ok, "summary": result.summary, "duration_ms": result.duration_ms}
                yield {"type": "tool_result", **step, "output": result.data}
                conv.messages.append({"role": "assistant", "content": result.summary})
                yield {"type": "done", "text": result.summary, "steps": [step], "conversation_id": conv.id}
                return
            declaration = re.search(r"деклараци\w*|отч[её]т для налоговой", date_question)
            wants_file = re.search(
                r"\b(?:напиш\w*|состав\w*|сдела\w*|подготов\w*|созда\w*|заполн\w*|"
                r"сформиру\w*|оформ\w*|скача\w*|собер\w*|нуж\w*|хочу|можно|давай)\b",
                date_question,
            )
            if intent == "declaration" or (declaration and wants_file and not re.search(
                r"\b(?:как|почему|зачем|когда|где|не надо|не нужно|не составляй|не заполняй)\b",
                date_question,
            )):
                result = self.registry.execute(ctx, "prepare_tax_declaration", {"request": user_text})
                if result.ui_event:
                    yield result.ui_event
                text = result.summary
                conv.messages.append({"role": "assistant", "content": text})
                yield {"type": "done", "text": text, "steps": [], "conversation_id": conv.id}
                return

            if (re.search(r"\bвыписку\b", user_text, re.I)
                    and re.search(r"\bза (?:последний|прошлый|предыдущий) месяц\b", user_text, re.I)
                    and not re.search(r"\b(?:отправь|пошли|перешли)\b", user_text, re.I)):
                previous_month = clock.today().replace(day=1) - timedelta(days=1)
                name = "get_ledger"
                args = {"period": previous_month.strftime("%Y-%m")}
                title, icon = self.registry.meta(name)
                call = {"id": uuid.uuid4().hex, "name": name, "title": title, "icon": icon, "input": args}
                yield {"type": "tool_call", **call}
                result = self.registry.execute(ctx, name, args)
                step = {**call, "ok": result.ok, "summary": result.summary, "duration_ms": result.duration_ms}
                yield {"type": "tool_result", **step, "output": result.data}
                text = result.summary
                if result.ok:
                    ledger = result.data
                    text = (
                        f"Операции по книге учёта за {ledger['period_label']}.\n"
                        f"• Доходы: {fmt_byn(round(ledger['income_total'] * 100))}\n"
                        f"• Расходы: {fmt_byn(round(ledger['expense_total'] * 100))}\n"
                        f"• Налоговая база: {fmt_byn(round(ledger['base_income'] * 100))}\n"
                        f"• Операций на проверке: {ledger['review_count']}\n\n"
                        "Строки операций доступны в «Как я это сделал». Полная книга за период — в разделе «Налоги»."
                    )
                conv.messages.append({"role": "assistant", "content": text})
                yield {"type": "done", "text": text, "steps": [step], "conversation_id": conv.id}
                return
            batch = payroll.salary_batch_command(user_text)
            if batch and not (batch["salary_before"] or batch["salary_after"] or offered_unpaid_salaries
                              or intent == "salary_batch"):
                text = "Уточни, что нужно перевести. Для выплаты зарплат напиши «Переведи зарплату всем»."
                conv.messages.append({"role": "assistant", "content": text})
                yield {"type": "done", "text": text, "steps": [], "conversation_id": conv.id}
                return
            if batch:
                conv.pending_salary = None
                conv.pending_salary_recipient = None
                conv.pending_recipient = None
                exclusions = re.split(r"\s*,\s*|\s+и\s+", batch["exclusions"]) if batch["exclusions"] else []
                try:
                    payment = service.prepare_salary_batch(db, exclusions, conv.id)
                    if payment is None:
                        text = "Среди выбранных сотрудников нет тех, кому зарплату ещё не переводили за этот месяц."
                    else:
                        card = serializers.payment_out(db, payment, with_token=True).model_dump(mode="json")
                        yield {"type": "confirmation_required", "payment": card}
                        text = f"Подготовил черновик зарплат на {fmt_byn(payment.amount_minor)}. Проверь получателей в карточке."
                        if card["risk"] and card["risk"]["shortfall"] > 0:
                            text = ("После выплаты не хватит средств на обязательные расходы. "
                                    f"Открыл черновик на {fmt_byn(payment.amount_minor)}. "
                                    "В карточке виден дефицит. Можно выбрать меньше сотрудников отдельной командой.")
                except BankError as error:
                    db.rollback()
                    text = error.message
                conv.messages.append({"role": "assistant", "content": text})
                yield {"type": "done", "text": text, "steps": [], "conversation_id": conv.id}
                return
            salary_command = payroll.salary_command(user_text)
            pending_salary = conv.pending_salary
            salary_query = " ".join(user_text.casefold().rstrip(".!? ").split())
            salary_list = intent == "salary_list" or re.fullmatch(
                r"(?:(?:покажи )?(?:список (?:сотрудников|работников)|сотрудников|работников|зарплаты)"
                r"|(?:кто |какие )?(?:мои|у меня) (?:работники|сотрудники)"
                r"|какие (?:у (?:меня|сотрудников|работников) )?зарплаты)", salary_query,
            )
            unpaid_salary = intent == "salary_remaining" or re.fullmatch(
                r"кому (?:(?:надо|нужно|ещ[её] надо|ещ[её] нужно|осталось) (?:перевести|переводить|выплатить|платить)"
                r"|(?:ещ[её] )?не (?:переводили|перевели|перев[её]л|выплатили|платили)) зарплату(?: в этом месяце)?",
                salary_query,
            )
            cancelled_salary_recipient = False
            pending_employee = conv.pending_salary_recipient
            if pending_employee and not (salary_list or unpaid_salary):
                conv.pending_salary_recipient = None
                if salary_command is None:
                    reply = salary_query.removeprefix("тогда ").removeprefix("выбери ")
                    matches = [employee for employee in payroll.employees_by_name(reply)
                               if employee in pending_employee.employees]
                    if matches:
                        salary_command = (reply, pending_employee.amount)
                    elif reply in {"нет", "отмени", "отмена", "не надо"}:
                        cancelled_salary_recipient = True
            if salary_command or pending_salary or salary_list or unpaid_salary or cancelled_salary_recipient:
                text = ""
                salary: payroll.PendingSalary | None = None
                if cancelled_salary_recipient:
                    text = "Отменил подготовку выплаты зарплаты."
                elif salary_command:
                    conv.pending_recipient = None
                    conv.pending_salary = None
                    employee_name, amount = salary_command
                    employees = payroll.employees_by_name(employee_name)
                    employee = employees[0] if len(employees) == 1 else None
                    recipient = payroll.counterparty(db, employee) if employee else None
                    if len(employees) > 1:
                        conv.pending_salary_recipient = PendingSalaryRecipient(employees, amount)
                        names = " или ".join(item.name for item in employees)
                        text = f"Кому перевести зарплату? {names}. Ответь фамилией."
                    elif employee is None or recipient is None:
                        text = "Не нашёл такого сотрудника. Напиши «Покажи зарплаты», чтобы увидеть список."
                    else:
                        usual, paid = payroll.usual_salary(db, employee, recipient.id)
                        requested = usual if amount is None else amount
                        if not 0 < requested <= 100_000_000:
                            text = "Укажи сумму зарплаты от 0,01 до 1 000 000 BYN."
                        elif requested != usual:
                            conv.pending_salary = payroll.PendingSalary(recipient.id, employee.name, usual, requested)
                            source = "Последняя выплаченная зарплата" if paid else "Обычная зарплата в демо"
                            text = (f"{employee.name}. {source} — {fmt_byn(usual)}. "
                                    f"Оставить {fmt_byn(requested)} или выбрать {fmt_byn(usual)}?")
                        else:
                            salary = payroll.PendingSalary(recipient.id, employee.name, usual, requested)
                elif salary_list or unpaid_salary:
                    rows = []
                    status = payroll.monthly_salary_status(db, today) if unpaid_salary else {}
                    for employee in payroll.EMPLOYEES:
                        recipient = payroll.counterparty(db, employee)
                        if recipient is None or status.get(recipient.id) is True:
                            continue
                        usual, _ = payroll.usual_salary(db, employee, recipient.id)
                        if recipient.id in status:
                            rows.append(f"• {employee.name} — выплачено частично")
                        else:
                            rows.append(f"• {employee.name} — {fmt_byn(usual)}")
                    conv.offered_unpaid_salaries = bool(unpaid_salary)
                    heading = f"Кому ещё нужно выплатить зарплату за {today:%m.%Y}" if unpaid_salary else "Зарплаты демосотрудников"
                    if rows:
                        text = heading + "\n" + "\n".join(rows)
                    else:
                        text = (f"Все сотрудники получили зарплату за {today:%m.%Y}."
                                if unpaid_salary else "В демобазе нет сотрудников.")
                elif pending_salary:
                    choice = pending_salary.choose(user_text)
                    if user_text.strip().casefold().rstrip(".!") in {"нет", "отмени", "отмена", "не надо"}:
                        conv.pending_salary = None
                        text = "Отменил подготовку выплаты зарплаты."
                    elif choice in {pending_salary.usual, pending_salary.requested}:
                        conv.pending_salary = None
                        salary = payroll.PendingSalary(
                            pending_salary.counterparty_id, pending_salary.name, pending_salary.usual, choice,
                        )
                    elif choice is not None or user_text.strip().casefold().rstrip(".!") in {"да", "подтверждаю"}:
                        text = (f"Какую сумму выбрать — {fmt_byn(pending_salary.usual)}"
                                f" или {fmt_byn(pending_salary.requested)}?")
                    else:
                        conv.pending_salary = None

                if salary:
                    result = self._execute_tool(conv, ctx, "create_payment", {
                        "counterparty_id": salary.counterparty_id, "amount": str(from_minor(salary.requested)),
                        "purpose": payroll.SALARY_PURPOSE,
                    })
                    text = result.summary
                    if result.ok and result.ui_event:
                        yield result.ui_event
                        if not result.data.get("risk"):
                            text = f"Подготовил зарплату для {salary.name} на {fmt_byn(salary.requested)}. Проверь карточку и запроси код."
                if text:
                    conv.messages.append({"role": "assistant", "content": text})
                    yield {"type": "done", "text": text, "steps": [], "conversation_id": conv.id}
                    return
            pending = conv.pending_recipient
            if pending:
                reply = re.sub(r"^тогда\s+", "", user_text.strip().casefold()).strip(' .«»"')
                choices = [item for item in pending.candidates if recipient_choice(reply, item[1], item[2])]
                bank_selected = pending.bank_name is not None and (
                    recipient_choice(reply, pending.bank_name) or normalize(reply) == normalize(pending.bank_name)
                )
                if bank_selected and not choices:
                    text = f"Для перевода в {pending.bank_name} нужны УНП и IBAN банка."
                    conv.messages.append({"role": "assistant", "content": text})
                    yield {"type": "done", "text": text, "steps": [], "conversation_id": conv.id}
                    return
                conv.pending_recipient = None
                if len(choices) == 1 and not bank_selected:
                    cp_id, name, _ = choices[0]
                    result = self._execute_tool(conv, ctx, "create_payment", {
                        "counterparty_id": cp_id, "amount": pending.amount, "purpose": pending.purpose,
                    })
                    if result.ok and result.ui_event:
                        yield result.ui_event
                        text = (result.summary if result.data.get("risk")
                                else f"Проверь перевод на {pending.amount} BYN для {name} в карточке подтверждения.")
                    else:
                        text = result.summary
                    conv.messages.append({"role": "assistant", "content": text})
                    yield {"type": "done", "text": text, "steps": [], "conversation_id": conv.id}
                    return
            savings = re.fullmatch(
                r"(?:скинь|отправь|переведи|переложи|отложи)\s+(\d+(?:[.,]\d{1,2})?)"
                r"\s*(?:byn|бун|рублей|рубля|рубль|руб\.?)?\s+на\s+(?:свой\s+)?"
                r"(?:накопления|накопительный(?:\s+сч[её]т)?)",
                user_text.strip().rstrip(".!"), re.I,
            )
            if savings:
                args = {"direction": "deposit", "amount": savings[1].replace(",", ".")}
                name = "prepare_savings"
                title, icon = self.registry.meta(name)
                call = {"id": uuid.uuid4().hex, "name": name, "title": title, "icon": icon, "input": args}
                yield {"type": "tool_call", **call}
                result = self.registry.execute(ctx, name, args)
                step = {**call, "ok": result.ok, "summary": result.summary, "duration_ms": result.duration_ms}
                yield {"type": "tool_result", **step, "output": result.data}
                text = result.summary
                if result.ok and result.ui_event:
                    yield result.ui_event
                    text += ". Проверь сумму и запроси код в карточке."
                conv.messages.append({"role": "assistant", "content": text})
                yield {"type": "done", "text": text, "steps": [step], "conversation_id": conv.id}
                return
            clarification = clarify_history_recipient(db, user_text, conv.messages[:-1], conv)
            if clarification:
                conv.messages.append({"role": "assistant", "content": clarification})
                yield {"type": "done", "text": clarification, "steps": [], "conversation_id": conv.id}
                return
            verb = r"(?:переведи|перешли|отправь|скинь)\s+"
            amount_pattern = r"(?P<amount>(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:[.,]\d{1,2})?)"
            currency = r"(?:byn|бун|рублей|рубля|рубль|руб\.?)"
            recipient_pattern = r"(?P<recipient>[^0-9!?]+?)"
            purpose_pattern = r"(?:\s+(?P<purpose>за\s+.+))?"
            command = user_text.strip().rstrip(".!")
            payment_command = re.fullmatch(
                verb + amount_pattern + rf"\s+(?:{currency}\s+)?" + recipient_pattern + purpose_pattern,
                command, re.I,
            ) or re.fullmatch(
                verb + recipient_pattern + r"\s+" + amount_pattern + rf"(?:\s*{currency})?" + purpose_pattern,
                command, re.I,
            )
            if payment_command:
                recipient = re.sub(r"^на\s+сч[её]т\s+", "", payment_command["recipient"].strip(), flags=re.I)
                amount = re.sub(r"\s+", "", payment_command["amount"]).replace(",", ".")
                purpose = payment_command["purpose"] or "Перевод средств"
                lookup = self.registry.execute(ctx, "find_counterparty", {"query": recipient})
                # Для кратких названий вроде «Ромашке» проверяем также именительный падеж.
                if (not lookup.data.get("exact") and not lookup.data.get("ambiguous")
                        and not lookup.data.get("history_match") and re.search(r"ке$", recipient, re.I)):
                    alternate = self.registry.execute(ctx, "find_counterparty", {"query": recipient[:-1] + "а"})
                    if alternate.data.get("exact") or alternate.data.get("ambiguous"):
                        lookup = alternate
                candidates = lookup.data.get("matches", [])
                if lookup.data.get("exact") and not lookup.data.get("ambiguous") and candidates:
                    result = self._execute_tool(conv, ctx, "create_payment", {
                        "counterparty_id": candidates[0]["id"], "amount": amount, "purpose": purpose,
                    })
                    text = result.summary
                    if result.ok and result.ui_event:
                        yield result.ui_event
                        if not result.data.get("risk"):
                            text += ". Проверь реквизиты в карточке."
                elif candidates:
                    conv.pending_recipient = PendingRecipient(
                        amount, purpose, None, [(item["id"], item["name"], item["unp"]) for item in candidates],
                    )
                    options = "\n".join(f"• {item['name']} — УНП {item['unp']}" for item in candidates)
                    text = f"Уточни получателя для перевода. Укажи полное название или УНП.\n{options}"
                else:
                    text = lookup.summary + ". Укажи полное название или УНП получателя."
                conv.messages.append({"role": "assistant", "content": text})
                yield {"type": "done", "text": text, "steps": [], "conversation_id": conv.id}
                return
            lookup = re.fullmatch(
                r'(?:найди(?:те)?\s+|покажи(?:те)?\s+)?реквизиты\s+(.{2,120})',
                user_text.strip().rstrip('?.!'), re.IGNORECASE,
            )
            if lookup:
                name = "find_counterparty"
                args = {"query": lookup[1]}
                result = self.registry.execute(ctx, name, args)
                if history := result.data.get("history_match"):
                    title, icon = self.registry.meta(name)
                    call = {"id": uuid.uuid4().hex, "name": name, "title": title, "icon": icon, "input": args}
                    step = {**call, "ok": result.ok, "summary": result.summary, "duration_ms": result.duration_ms}
                    text = (f"{history['name']} есть в выписке. В этих операциях отсутствуют платёжные реквизиты "
                            "получателя. Для нового перевода пришлите его УНП и IBAN.")
                    conv.messages.append({"role": "assistant", "content": text})
                    yield {"type": "tool_call", **call}
                    yield {"type": "tool_result", **step, "output": result.data}
                    yield {"type": "done", "text": text, "steps": [step], "conversation_id": conv.id}
                    return
            try:
                for _ in range(self.settings.llm_max_steps):
                    turn: TurnComplete | None = None
                    async for ev in self.provider.stream_turn(system, conv.messages, tools):
                        if isinstance(ev, TextDelta):
                            yield {"type": "text_delta", "text": ev.text}
                        else:
                            turn = ev
                    if turn is None:
                        raise LLMError("Пустой ответ модели")
                    conv.messages.append({"role": "assistant", "content": turn.assistant_content})
                    if turn.text:
                        texts.append(turn.text)

                    if turn.stop_reason == "refusal":
                        yield {"type": "error", "message": "Модель отказалась отвечать на этот запрос.", "retryable": False}
                        break
                    if turn.stop_reason != "tool_use" or not turn.tool_calls:
                        if turn.stop_reason == "max_tokens":
                            yield {"type": "error", "message": "Ответ получился слишком длинным и был обрезан.",
                                   "retryable": True}
                        break

                    results = []
                    # Поиск должен завершиться до черновика, даже если модель запросила их одним пакетом.
                    for call in sorted(turn.tool_calls, key=lambda call: call.name == "create_payment"):
                        title, icon = self.registry.meta(call.name)
                        yield {"type": "tool_call", "id": call.id, "name": call.name, "title": title, "icon": icon,
                               "input": call.input}
                        if call.name == "prepare_salary_batch" and intent != "salary_batch":
                            res = ToolResult(call.name, False, {}, "Уточни, нужно ли подготовить зарплату всем.", 0)
                        else:
                            res = self._execute_tool(conv, ctx, call.name, call.input)
                        step = {"id": call.id, "name": call.name, "title": title, "icon": icon, "input": call.input,
                                "ok": res.ok, "summary": res.summary, "duration_ms": res.duration_ms}
                        steps.append(step)
                        yield {"type": "tool_result", **step, "output": res.data}
                        if res.data.get("supplier_confirmation_required"):
                            conv.messages[-1] = {"role": "assistant", "content": res.summary}
                            yield {"type": "done", "text": res.summary, "steps": steps, "conversation_id": conv.id}
                            return
                        if call.name == "find_counterparty" and res.data.get("ambiguous"):
                            options = "\n".join(
                                f"• {item['name']} — УНП {item['unp']}"
                                for item in res.data["matches"]
                            )
                            text = f"Кому перевести? Укажи полное название или УНП получателя.\n{options}"
                            # Не оставляем в истории незавершённый пакет вызовов модели.
                            conv.messages[-1] = {"role": "assistant", "content": text}
                            yield {"type": "done", "text": text, "steps": steps, "conversation_id": conv.id}
                            return
                        if res.ui_event:
                            if res.ui_event["type"] in {"confirmation_required", "draft_updated", "file_ready"}:
                                yield res.ui_event
                            else:
                                yield {"type": "data_changed", "scope": res.ui_event["type"]}
                        results.append({"type": "tool_result", "tool_use_id": call.id, "content": _truncate(res.data),
                                        **({} if res.ok else {"is_error": True})})
                    conv.messages.append({"role": "user", "content": results})
                else:
                    yield {"type": "error", "message": "Агент сделал слишком много шагов и остановился.", "retryable": True}
            except LLMError as e:
                # Откатываем историю этого хода, чтобы следующий запрос начался с корректного состояния
                del conv.messages[history_len:]
                yield {"type": "error", "message": e.message, "retryable": e.retryable}
                return

        yield {"type": "done", "text": "\n\n".join(texts), "steps": steps, "conversation_id": conv.id}
