"""Абстракция над LLM-провайдером.

Цикл агента знает только этот интерфейс. Чтобы сменить провайдера, достаточно
реализовать LLMProvider.stream_turn (см. anthropic_provider.py и FakeProvider в тестах).
История сообщений хранится в формате Messages API (role + content-блоки).
"""
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class ToolCall:
    id: str
    name: str
    input: dict[str, Any]


@dataclass
class TextDelta:
    text: str


@dataclass
class TurnComplete:
    """Итог одного ответа модели."""

    assistant_content: list[Any]  # блоки как есть — для истории (включая служебные)
    tool_calls: list[ToolCall] = field(default_factory=list)
    stop_reason: str = "end_turn"  # end_turn | tool_use | max_tokens | refusal
    text: str = ""


StreamEvent = TextDelta | TurnComplete


class LLMError(Exception):
    """Ошибка провайдера, понятная пользователю."""

    def __init__(self, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.retryable = retryable


class LLMProvider(Protocol):
    def stream_turn(
        self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> AsyncIterator[StreamEvent]: ...


class NotConfiguredProvider:
    """Заглушка, если ключ не задан: агент честно сообщает, что LLM не настроен."""

    async def stream_turn(self, system, messages, tools) -> AsyncIterator[StreamEvent]:
        raise LLMError("Модель не настроена. Проверьте LLM_PROVIDER и параметры выбранного провайдера в backend/.env (например, OLLAMA_MODEL, COMPATIBLE_BASE_URL, OPENAI_API_KEY, ANTHROPIC_API_KEY или GEMINI_API_KEY). Затем перезапустите backend.")
        yield  # pragma: no cover  — делает функцию асинхронным генератором
