"""Проверка каналов OTP без запуска приложения.

    cd backend && .venv/bin/python check_notify.py --channel telegram
    cd backend && .venv/bin/python check_notify.py --channel email

Скрипт читает ключи только из backend/.env и печатает лишь факт отправки и
маскированного получателя. Сам код и секреты в вывод не попадают.
"""
import argparse

from app.config import get_settings
from app.services import notify


def main() -> int:
    p = argparse.ArgumentParser(description="Проверить отправку кода подтверждения")
    p.add_argument("--channel", choices=["telegram", "email"], default="telegram")
    args = p.parse_args()

    settings = get_settings()
    channels = settings.configured_otp_channels
    if args.channel not in channels:
        print(f"Канал {args.channel} не настроен. Настроены: {', '.join(channels) or 'нет'}.")
        print("Заполните ключи в backend/.env и перезапустите скрипт.")
        return 1
    try:
        result = notify.send_code(settings, "123456", 0, channels=[args.channel])
    except notify.NotifyError as e:
        print(f"Ошибка отправки: {e.message}")
        return 1
    for row in result:
        print(f"Канал {row['channel']}: отправлено, получатель {row['recipient']}.")
    print("Если сообщение не пришло, проверьте токен/chat ID или настройки SMTP.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
