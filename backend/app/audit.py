"""Журнал аудита: каждое действие с деньгами и данными пишется в БД."""
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from .models import AuditEvent


def log(
    db: Session,
    *,
    actor: str,
    action: str,
    summary: str,
    entity: str | None = None,
    entity_id: int | None = None,
    details: dict[str, Any] | None = None,
    conversation_id: str | None = None,
) -> AuditEvent:
    event = AuditEvent(
        ts=datetime.now(),
        actor=actor,
        action=action,
        entity=entity,
        entity_id=entity_id,
        summary=summary,
        details=details or {},
        conversation_id=conversation_id,
    )
    db.add(event)
    db.flush()
    return event
