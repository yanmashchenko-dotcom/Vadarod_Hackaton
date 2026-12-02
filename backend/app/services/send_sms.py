#!/usr/bin/env python3
"""Отправка уже сгенерированного OTP обычным SMS через Twilio.

Python 3.10+, внешних пакетов нет. В окружении задайте:
  TWILIO_ACCOUNT_SID           SID аккаунта (AC...)
  TWILIO_API_KEY_SID           SID API-ключа (SK...)
  TWILIO_API_KEY_SECRET        секрет API-ключа
  TWILIO_MESSAGING_SERVICE_SID SID сервиса отправки (MG...)

У Messaging Service должен быть настроен отправитель для страны получателя.
Для Беларуси Twilio рекомендует предварительно зарегистрированный Sender ID.
CLI из backend/: python3 -m app.services.send_sms +375291234567
Модуль: send_sms.send_otp_sms(phone, code) -> (message_sid, status)
Скрипт передаёт код провайдеру. Выпуск, срок действия и проверка OTP остаются в RISK.

Документация: https://www.twilio.com/docs/messaging/api/message-resource
Беларусь: https://www.twilio.com/en-us/guidelines/by/sms
"""

import argparse
import getpass
import http.client
import json
import os
import re
import sys
from base64 import b64encode
from collections.abc import Mapping
from urllib.parse import urlencode


class SmsError(RuntimeError):
    """Провайдер отклонил запрос либо результат отправки неизвестен."""


def _env(environ: Mapping[str, str], name: str, pattern: str = "") -> str:
    value = environ.get(name, "").strip()
    if not value or (pattern and not re.fullmatch(pattern, value)):
        raise ValueError(f"Заполните {name} корректным значением.")
    return value


def send_otp_sms(
    phone: str, code: str, *, environ: Mapping[str, str] | None = None,
) -> tuple[str, str]:
    """Возвращает ID SMS и статус Twilio. accepted/queued означают приём в обработку."""
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}", phone):
        raise ValueError("Укажите телефон в международном формате, например +375291234567.")
    if not re.fullmatch(r"[0-9]{6}", code):
        raise ValueError("Код должен содержать ровно шесть цифр.")

    environ = os.environ if environ is None else environ
    account = _env(environ, "TWILIO_ACCOUNT_SID", r"AC[0-9a-fA-F]{32}")
    key = _env(environ, "TWILIO_API_KEY_SID", r"SK[0-9a-fA-F]{32}")
    secret = _env(environ, "TWILIO_API_KEY_SECRET")
    service = _env(environ, "TWILIO_MESSAGING_SERVICE_SID", r"MG[0-9a-fA-F]{32}")
    authorization = b64encode(f"{key}:{secret}".encode("utf-8")).decode("ascii")
    body = urlencode({"To": phone, "MessagingServiceSid": service, "Body": f"Ваш код: {code}"}).encode("ascii")

    connection = http.client.HTTPSConnection("api.twilio.com", timeout=15)
    try:
        connection.request(
            "POST",
            f"/2010-04-01/Accounts/{account}/Messages.json",
            body,
            {"Authorization": f"Basic {authorization}", "Content-Type": "application/x-www-form-urlencoded"},
        )
        response = connection.getresponse()
        status_code = response.status
        raw = response.read(64 * 1024)
    except (OSError, http.client.HTTPException):
        raise SmsError("Ответ Twilio не получен. Проверьте журнал Twilio перед повтором.") from None
    finally:
        connection.close()

    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}

    if status_code != 201:
        api_code = payload.get("code")
        suffix = f", код {api_code}" if type(api_code) is int else ""
        raise SmsError(f"Twilio отклонил запрос (HTTP {status_code}{suffix}).")

    message_sid = payload.get("sid")
    status = payload.get("status")
    if not isinstance(message_sid, str) or not re.fullmatch(r"SM[0-9a-fA-F]{32}", message_sid):
        raise SmsError("Twilio вернул неожиданный ответ. Проверьте журнал перед повтором.")
    if isinstance(status, str) and status in {"failed", "undelivered", "canceled"}:
        raise SmsError(f"Twilio сообщил о сбое доставки ({status}). ID сообщения {message_sid}.")
    if not isinstance(status, str) or status not in {"accepted", "queued", "sending", "sent", "delivered"}:
        raise SmsError(f"Twilio вернул неизвестный статус. ID сообщения {message_sid}.")
    return message_sid, status


def main() -> int:
    parser = argparse.ArgumentParser(description="Отправить один шестизначный код через SMS.")
    parser.add_argument("phone", help="номер получателя в формате +375291234567")
    args = parser.parse_args()
    if not sys.stdin.isatty():
        parser.error("Запустите скрипт в терминале для скрытого ввода кода.")
    try:
        message_sid, status = send_otp_sms(args.phone, getpass.getpass("Код для SMS: ").strip())
    except (SmsError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print("\nВвод отменён.", file=sys.stderr)
        return 1
    print(f"Статус Twilio: {status}. ID сообщения: {message_sid}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
