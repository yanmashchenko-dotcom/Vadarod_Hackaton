"""Получить chat.id для TELEGRAM_CHAT_ID, не печатая токен бота.

    # 1) вписать TELEGRAM_BOT_TOKEN в backend/.env
    # 2) написать боту в личку (например, /start)
    cd backend && .venv/bin/python bot_chat_id.py

Скрипт читает токен только из .env и выводит только chat.id — сам токен
в консоль, журнал и чат не попадает.
"""
import sys

import httpx

from app.config import get_settings


def main() -> int:
    token = get_settings().telegram_bot_token
    if not token:
        print("TELEGRAM_BOT_TOKEN не задан. Впишите новый токен в backend/.env.")
        return 1

    try:
        response = httpx.get(
            f"https://api.telegram.org/bot{token}/getUpdates", timeout=10
        )
    except httpx.HTTPError:
        print("Не удалось обратиться к Telegram. Проверьте интернет и повторите.")
        return 1

    if response.status_code != 200:
        print(f"Telegram отклонил запрос (HTTP {response.status_code}). Проверьте токен в backend/.env.")
        return 1

    try:
        updates = response.json().get("result", [])
    except ValueError:
        print("Telegram вернул неожиданный ответ. Повторите попытку.")
        return 1

    found: list[tuple[int, str, str]] = []
    for update in updates:
        message = (update.get("message") or update.get("edited_message")
                   or update.get("channel_post") or {})
        chat = message.get("chat") or {}
        if chat.get("id") is None:
            continue
        who = chat.get("username") or chat.get("first_name") or ""
        row = (chat["id"], chat.get("type", "private"), who)
        if row not in found:
            found.append(row)

    if not found:
        print("Сообщений пока нет. Напишите боту в личку (например, /start) и повторите.")
        return 1

    print(" chat.id для TELEGRAM_CHAT_ID:")
    for chat_id, chat_type, who in found:
        label = f" — {who}" if who else ""
        print(f"  {chat_id}  [{chat_type}]{label}")
    print("Возьмите id своего личного чата [private] и впишите его в backend/.env.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
