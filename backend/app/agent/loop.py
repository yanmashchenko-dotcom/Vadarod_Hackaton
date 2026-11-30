"""Цикл агента: LLM ↔ инструменты, с потоком событий для UI.

События (NDJSON, одна строка — одно событие):
  run_started        {run_id, conversation_id}
  text_delta         {text}
  tool_call          {id, name, title, icon, input}
  tool_result        {id, name, ok, summary, output, duration_ms}
  confirmation_required {payment}   — карточка подтверждения (с токеном, только для UI)
  data_changed       {scope}        — UI стоит обновить вкладки
  error              {message, retryable}
  done               {text, steps}
"""
import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from .. import audit, clock
from ..config import Settings
from ..db import SessionLocal
from ..mock_bank import service
from ..services.money import fmt_byn
from ..tools.registry import ToolContext, ToolRegistry
from .llm import LLMError, LLMProvider, TextDelta, TurnComplete
from .prompts import build_system_prompt

MAX_TOOL_OUTPUT_CHARS = 12000


@dataclass
class Conversation:
    id: str
    messages: list[dict[str, Any]] = field(default_factory=list)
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


class AgentRunner:
    def __init__(self, provider: LLMProvider, registry: ToolRegistry, settings: Settings,
                 store: ConversationStore | None = None) -> None:
        self.provider = provider
        self.registry = registry
        self.settings = settings
        self.store = store or ConversationStore()

    async def run(self, user_text: str, conversation_id: str | None = None) -> AsyncIterator[dict[str, Any]]:
        conv = self.store.get_or_create(conversation_id)
        async with conv.lock:
            async for ev in self._run_locked(conv, user_text):
                yield ev

    async def _run_locked(self, conv: Conversation, user_text: str) -> AsyncIterator[dict[str, Any]]:
        run_id = uuid.uuid4().hex[:12]
        yield {"type": "run_started", "run_id": run_id, "conversation_id": conv.id}
        system = build_system_prompt(self.settings.owner_name, clock.today())
        tools = self.registry.schemas()
        history_len = len(conv.messages)
        conv.messages.append({"role": "user", "content": user_text})
        steps: list[dict[str, Any]] = []
        texts: list[str] = []

        with SessionLocal() as db:
            audit.log(db, actor="user", action="agent.request", summary=user_text[:300], conversation_id=conv.id)
            db.commit()
            ctx = ToolContext(db=db, settings=self.settings, conversation_id=conv.id)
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
                    for call in turn.tool_calls:
                        title, icon = self.registry.meta(call.name)
                        yield {"type": "tool_call", "id": call.id, "name": call.name, "title": title, "icon": icon,
                               "input": call.input}
                        res = self.registry.execute(ctx, call.name, call.input)
                        step = {"id": call.id, "name": call.name, "title": title, "icon": icon, "input": call.input,
                                "ok": res.ok, "summary": res.summary, "duration_ms": res.duration_ms}
                        steps.append(step)
                        yield {"type": "tool_result", **step, "output": res.data}
                        if res.ui_event:
                            if res.ui_event["type"] == "confirmation_required":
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
