"""Провайдер на Anthropic Messages API (стриминг + tool use)."""
from collections.abc import AsyncIterator
from typing import Any

import anthropic

from .llm import LLMError, StreamEvent, TextDelta, ToolCall, TurnComplete

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicProvider:
    def __init__(self, api_key: str, model: str, fallbacks: bool = True, max_tokens: int = 16000) -> None:
        self.client = anthropic.AsyncAnthropic(api_key=api_key)
        self.model = model
        self.fallbacks = fallbacks
        self.max_tokens = max_tokens

    async def stream_turn(
        self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> AsyncIterator[StreamEvent]:
        params: dict[str, Any] = dict(
            model=self.model,
            max_tokens=self.max_tokens,
            system=system,
            messages=messages,
            tools=[{**t, "eager_input_streaming": True} for t in tools],
            output_config={"effort": "medium"},
        )
        if self.fallbacks:
            # Если основная модель откажет по политике, API сам продолжит ответ на резервной модели.
            params.update(betas=[FALLBACK_BETA], fallbacks="default")
        try:
            async with self.client.beta.messages.stream(**params) as stream:
                async for event in stream:
                    if event.type == "content_block_delta" and event.delta.type == "text_delta":
                        yield TextDelta(event.delta.text)
                final = await stream.get_final_message()
        except anthropic.AuthenticationError as e:
            raise LLMError("Неверный ANTHROPIC_API_KEY. Проверьте ключ в backend/.env.") from e
        except anthropic.RateLimitError as e:
            raise LLMError("Превышен лимит запросов к LLM. Подождите немного и повторите.", retryable=True) from e
        except anthropic.APIStatusError as e:
            raise LLMError(f"LLM-сервис вернул ошибку {e.status_code}. Повторите запрос.", retryable=e.status_code >= 500) from e
        except anthropic.APIConnectionError as e:
            raise LLMError("Нет соединения с LLM-сервисом. Проверьте интернет на компьютере с backend.", retryable=True) from e

        calls = [ToolCall(b.id, b.name, b.input if isinstance(b.input, dict) else {})
                 for b in final.content if b.type == "tool_use"]
        text = "".join(b.text for b in final.content if b.type == "text")
        yield TurnComplete(assistant_content=list(final.content), tool_calls=calls,
                           stop_reason=final.stop_reason or "end_turn", text=text)
