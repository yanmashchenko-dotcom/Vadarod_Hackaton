"""HTTP-эндпоинты агента: стриминг NDJSON и обычный ответ (fallback)."""
import json
from functools import lru_cache
from typing import Literal

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator

from ..config import get_settings
from ..tools.bank_tools import REGISTRY
from .anthropic_provider import AnthropicProvider
from .gemini_provider import GeminiProvider
from .llm import LLMProvider, NotConfiguredProvider
from .openai_provider import OLLAMA_BASE_URL, OpenAIProvider
from .loop import AgentRunner, describe_ui_event

router = APIRouter(prefix="/api/agent", tags=["agent"])


class UiEvent(BaseModel):
    type: Literal["payment_confirmed", "payment_cancelled"]
    payment_id: int


class ChatRequest(BaseModel):
    conversation_id: str | None = Field(None, max_length=64)
    message: str | None = Field(None, max_length=2000)
    event: UiEvent | None = None

    @model_validator(mode="after")
    def one_of(self):
        if bool(self.message and self.message.strip()) == bool(self.event):
            raise ValueError("Передайте либо message, либо event")
        return self


def make_provider() -> LLMProvider:
    s = get_settings()
    provider = s.resolved_llm_provider
    if provider == "ollama":
        return OpenAIProvider("ollama", s.ollama_model, OLLAMA_BASE_URL,
                              reasoning_effort="none", trust_env=False)
    if provider == "compatible":
        return OpenAIProvider(
            s.compatible_api_key.strip(), s.compatible_model.strip(), s.compatible_base_url.strip(),
            provider_name="Локальный сервер модели" if s.compatible_is_local else "Совместимый API модели",
            trust_env=not s.compatible_is_local,
        )
    if provider == "gemini":
        return GeminiProvider(s.gemini_api_key, s.gemini_model)
    if provider == "openai":
        return OpenAIProvider(s.openai_api_key, s.openai_model, s.openai_base_url)
    if provider != "anthropic":
        return NotConfiguredProvider()
    return AnthropicProvider(s.anthropic_api_key, s.llm_model, fallbacks=s.llm_fallbacks)


@lru_cache
def get_runner() -> AgentRunner:
    return AgentRunner(make_provider(), REGISTRY, get_settings(), route_requests=True)


@router.post("/chat")
async def chat(body: ChatRequest, stream: bool = Query(True, description="false — вернуть все события одним JSON")):
    runner = get_runner()
    text = body.message.strip() if body.message else describe_ui_event(body.event.model_dump())
    events = runner.run(text, body.conversation_id, from_ui=body.event is not None)

    if not stream:
        return {"events": [ev async for ev in events]}

    async def ndjson():
        async for ev in events:
            yield json.dumps(ev, ensure_ascii=False, default=str) + "\n"

    return StreamingResponse(ndjson(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/tools")
def list_tools() -> list[dict]:
    """Описание инструментов — для прозрачности (видно, что инструмента подтверждения нет)."""
    return [{"name": t.name, "title": t.title, "icon": t.icon, "description": t.description} for t in REGISTRY.tools.values()]
