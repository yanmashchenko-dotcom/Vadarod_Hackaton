"""Реестр инструментов агента.

Каждый инструмент — это Pydantic-модель параметров + обработчик. Реестр:
* генерирует JSON Schema для LLM из Pydantic-модели;
* валидирует аргументы от LLM (модель может ошибиться — это не исключение, а ответ с ошибкой);
* переводит доменные ошибки банка в структурированный результат, который агент объясняет пользователю;
* пишет каждый вызов в журнал аудита.
"""
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from .. import audit
from ..config import Settings
from ..errors import BankError


def _inline_refs(schema: dict[str, Any]) -> dict[str, Any]:
    """Подставляет $defs вместо $ref и убирает служебные title — компактная схема для LLM."""
    defs = schema.pop("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                siblings = {k: v for k, v in node.items() if k != "$ref"}
                return {**walk(defs[node["$ref"].split("/")[-1]]), **walk(siblings)}
            return {k: walk(v) for k, v in node.items() if k != "title"}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    return walk(schema)


@dataclass
class ToolContext:
    db: Session
    settings: Settings
    conversation_id: str | None = None
    bank: object | None = None  # BankDataProvider: zip | api | esb


@dataclass
class ToolOutput:
    """Что вернул обработчик: данные для LLM, короткое резюме для UI и (опционально) событие для UI."""

    data: dict[str, Any]
    summary: str
    ui_event: dict[str, Any] | None = None


@dataclass
class ToolResult:
    name: str
    ok: bool
    data: dict[str, Any]
    summary: str
    duration_ms: int
    ui_event: dict[str, Any] | None = None


@dataclass
class Tool:
    name: str
    title: str  # подпись узла в панели «Шаги агента»
    icon: str  # имя иконки Ionicons для UI
    description: str
    params: type[BaseModel]
    handler: Callable[[ToolContext, Any], ToolOutput]

    def schema(self) -> dict[str, Any]:
        schema = _inline_refs(self.params.model_json_schema())
        return {"name": self.name, "description": self.description, "input_schema": schema}


@dataclass
class ToolRegistry:
    tools: dict[str, Tool] = field(default_factory=dict)

    def register(self, tool: Tool) -> None:
        if tool.name in self.tools:
            raise ValueError(f"Инструмент {tool.name} уже зарегистрирован")
        self.tools[tool.name] = tool

    def schemas(self) -> list[dict[str, Any]]:
        return [t.schema() for t in self.tools.values()]

    def meta(self, name: str) -> tuple[str, str]:
        tool = self.tools.get(name)
        return (tool.title, tool.icon) if tool else (name, "construct-outline")

    def execute(self, ctx: ToolContext, name: str, raw_input: dict[str, Any]) -> ToolResult:
        started = time.perf_counter()
        tool = self.tools.get(name)
        if tool is None:
            result = ToolResult(name, False, {"error": {"code": "unknown_tool", "message": f"Нет инструмента {name}"}},
                                f"Неизвестный инструмент {name}", 0)
        else:
            try:
                args = tool.params.model_validate(raw_input or {})
                out = tool.handler(ctx, args)
                result = ToolResult(name, True, out.data, out.summary, 0, out.ui_event)
            except ValidationError as e:
                errors = [{"field": ".".join(map(str, err["loc"])), "message": err["msg"]} for err in e.errors()]
                result = ToolResult(name, False, {"error": {"code": "invalid_arguments", "message":
                                    "Некорректные параметры инструмента", "details": errors}},
                                    "Некорректные параметры", 0)
            except BankError as e:
                ctx.db.rollback()
                result = ToolResult(name, False, {"error": e.to_dict()}, e.message, 0)
        result.duration_ms = int((time.perf_counter() - started) * 1000)
        audit.log(
            ctx.db,
            actor="agent",
            action="agent.tool_call",
            summary=f"{name}: {result.summary}",
            details={"tool": name, "input": raw_input, "ok": result.ok, "duration_ms": result.duration_ms},
            conversation_id=ctx.conversation_id,
        )
        ctx.db.commit()
        return result
