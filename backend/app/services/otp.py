"""Одноразовые коды подтверждения: хеш, TTL, лимит попыток, повторная отправка."""
import hashlib
import secrets
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .. import audit, clock
from ..config import Settings
from ..errors import BankError, InvalidToken
from ..models import OtpChallenge
from . import notify


class RateLimited(BankError):
    status_code = 429
    code = "otp_rate_limited"


def _digest(code: str, salt: str) -> str:
    return hashlib.sha256(f"{salt}:{code}".encode()).hexdigest()


def issue(
    db: Session,
    settings: Settings,
    *,
    payment_id: int,
    conversation_id: str | None = None,
) -> OtpChallenge:
    """Генерирует код, отправляет его реальными каналами и сохраняет только хеш."""
    now = clock.now()
    active = db.scalar(
        select(OtpChallenge).where(
            OtpChallenge.payment_id == payment_id,
            OtpChallenge.consumed_at.is_(None),
            OtpChallenge.expires_at > now,
        ).order_by(OtpChallenge.id.desc())
    )
    if active and (now - active.created_at) < timedelta(seconds=settings.otp_resend_seconds):
        raise RateLimited(
            f"Код уже отправлен. Повторную отправку можно запросить через {settings.otp_resend_seconds} с.",
            retry_after=settings.otp_resend_seconds,
        )
    code = f"{secrets.randbelow(1_000_000):06d}"
    salt = secrets.token_hex(16)
    challenge = OtpChallenge(
        payment_id=payment_id,
        salt=salt,
        code_hash=_digest(code, salt),
        attempts=0,
        max_attempts=settings.otp_max_attempts,
        expires_at=now + timedelta(seconds=settings.otp_ttl_seconds),
        created_at=now,
        conversation_id=conversation_id,
    )
    # Сначала реальная отправка: если она не удалась, в БД ничего не попадает.
    recipients = notify.send_code(settings, code, payment_id)
    challenge.channel_info = recipients
    db.add(challenge)
    db.flush()
    audit.log(
        db,
        actor="user",
        action="payment.otp_sent",
        entity="payment",
        entity_id=payment_id,
        summary=f"Код подтверждения отправлен: {', '.join(r['channel'] for r in recipients)}",
        details={"channels": recipients, "expires_in_seconds": settings.otp_ttl_seconds},
        conversation_id=conversation_id,
    )
    db.commit()
    return challenge


def verify(
    db: Session,
    settings: Settings,
    *,
    payment_id: int,
    code: str,
    conversation_id: str | None = None,
) -> OtpChallenge:
    """Проверяет код. При успехе помечает вызов одноразовым."""
    challenge = db.scalar(
        select(OtpChallenge).where(
            OtpChallenge.payment_id == payment_id,
            OtpChallenge.consumed_at.is_(None),
        ).order_by(OtpChallenge.id.desc())
    )
    if challenge is None:
        raise InvalidToken("Код подтверждения не отправлялся. Нажмите «Отправить код».")
    now = clock.now()
    if challenge.expires_at <= now:
        raise InvalidToken("Срок действия кода истёк. Запросите новый код.")
    if challenge.attempts >= challenge.max_attempts:
        raise InvalidToken("Слишком много неверных попыток. Запросите новый код.")
    if not secrets.compare_digest(challenge.code_hash, _digest(code.strip(), challenge.salt)):
        challenge.attempts += 1
        audit.log(
            db,
            actor="user",
            action="payment.otp_rejected",
            entity="payment",
            entity_id=payment_id,
            summary=f"Неверный код подтверждения для платежа #{payment_id} (попытка {challenge.attempts})",
            details={"attempts": challenge.attempts, "max_attempts": challenge.max_attempts},
            conversation_id=conversation_id,
        )
        db.commit()
        left = challenge.max_attempts - challenge.attempts
        raise InvalidToken("Неверный код подтверждения." + (f" Осталось попыток: {left}." if left else " Запросите новый код."))
    consumed = db.execute(update(OtpChallenge).where(
        OtpChallenge.id == challenge.id, OtpChallenge.consumed_at.is_(None),
        OtpChallenge.attempts < OtpChallenge.max_attempts,
    ).values(consumed_at=now))
    if consumed.rowcount != 1:
        raise InvalidToken("Код уже использован или исчерпан лимит попыток. Запросите новый код.")
    return challenge
