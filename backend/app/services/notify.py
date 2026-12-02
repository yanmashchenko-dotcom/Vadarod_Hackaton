"""Реальная отправка одноразового кода: Telegram Bot API, SMTP и Twilio SMS.

В сообщении только код (и номер платежа в письме) — никаких сумм, контрагентов и иных
банковских данных. Сам код не возвращается в API, не пишется в журнал и не
попадает в ответы агента. При отсутствии ключей подтверждение недоступно.
"""
import smtplib
from email.message import EmailMessage
from html import escape

import httpx

from ..config import Settings
from ..errors import BankError
from .send_sms import SmsError, send_otp_sms


class NotifyError(BankError):
    status_code = 503
    code = "notify_unavailable"


class NotifyNotConfigured(BankError):
    status_code = 409
    code = "otp_channel_not_configured"


def mask_email(address: str) -> str:
    if "@" not in address:
        return "e***"
    local, domain = address.rsplit("@", 1)
    head = local[0] if local else "*"
    return f"{head}***@{domain}"


def mask_telegram(chat_id: str) -> str:
    return f"t***{chat_id[-4:]}" if chat_id else "t***"


def otp_message(payment_id: int) -> str:
    """Текст сообщения намеренно беден данными: только код и номер платежа."""
    return (
        "RISK: код подтверждения платежа. "
        f"Платёж №{payment_id}. Никому не сообщайте этот код."
    )


def _send_telegram(settings: Settings, code: str) -> dict:
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
    payload = {
        "chat_id": settings.telegram_chat_id,
        "text": f"Ваш код: <b>{escape(code)}</b>",
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    try:
        try:
            res = httpx.post(url, json=payload, timeout=10.0)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            # Telegram ещё не получил запрос. При таймауте ответа повтор оставляем пользователю.
            res = httpx.post(url, json=payload, timeout=10.0)
    except httpx.HTTPError as e:
        raise NotifyError("Не удалось отправить код через Telegram. Попробуйте ещё раз.") from e
    if res.status_code >= 400:
        # Не включаем тело ответа: там может быть служебная информация о боте.
        raise NotifyError(f"Telegram отклонил отправку (HTTP {res.status_code}). Проверьте токен и chat ID.")
    return {"channel": "telegram", "recipient": mask_telegram(settings.telegram_chat_id), "status": "sent"}


def _send_email(settings: Settings, code: str, payment_id: int) -> dict:
    msg = EmailMessage()
    msg["Subject"] = "Код подтверждения платежа — Vadarod"
    msg["From"] = settings.smtp_from or settings.smtp_user
    msg["To"] = settings.owner_email
    msg.set_content(f"{otp_message(payment_id)} Код: {code}\n\nЕсли это не вы — проигнорируйте сообщение.")
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
            if settings.smtp_use_tls:
                smtp.starttls()
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(msg)
    except (smtplib.SMTPException, OSError) as e:
        raise NotifyError(f"Не удалось отправить письмо: {type(e).__name__}") from e
    return {"channel": "email", "recipient": mask_email(settings.owner_email), "status": "sent"}


def _send_sms(settings: Settings, code: str) -> dict:
    try:
        send_otp_sms(settings.owner_phone, code, environ={
            "TWILIO_ACCOUNT_SID": settings.twilio_account_sid,
            "TWILIO_API_KEY_SID": settings.twilio_api_key_sid,
            "TWILIO_API_KEY_SECRET": settings.twilio_api_key_secret,
            "TWILIO_MESSAGING_SERVICE_SID": settings.twilio_messaging_service_sid,
        })
    except ValueError as exc:
        raise NotifyNotConfigured(str(exc)) from exc
    except SmsError as exc:
        raise NotifyError(str(exc)) from exc
    return {"channel": "sms", "recipient": f"+***{settings.owner_phone[-4:]}", "status": "sent"}


def send_code(settings: Settings, code: str, payment_id: int, channels: list[str] | None = None) -> list[dict]:
    """Отправляет код по настроенным каналам. Возвращает только маски получателей."""
    targets = channels if channels is not None else settings.configured_otp_channels
    if not targets:
        raise NotifyNotConfigured(
            "Не настроен канал отправки кода. Укажите TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID "
            "для Telegram, SMTP_* и OWNER_EMAIL для почты либо TWILIO_* и OWNER_PHONE для SMS."
        )
    sent: list[dict] = []
    for channel in targets:
        if channel == "telegram":
            sent.append(_send_telegram(settings, code))
        elif channel == "email":
            sent.append(_send_email(settings, code, payment_id))
        elif channel == "sms":
            sent.append(_send_sms(settings, code))
    return sent
