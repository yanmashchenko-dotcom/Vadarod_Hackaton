"""Настройки приложения. Читаются из переменных окружения и backend/.env."""
from functools import lru_cache
from urllib.parse import urlsplit

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Провайдер LLM: ollama | anthropic | gemini | openai | compatible. Пусто — выбирается по заданному ключу.
    llm_provider: str = ""
    ollama_model: str = "qwen3:8b"
    anthropic_api_key: str = ""
    llm_model: str = "claude-opus-5-5"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    # OpenAI-совместимый API: официальный OpenAI или разрешённый шлюз.
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_base_url: str = "https://api.openai.com/v1"
    compatible_base_url: str = ""
    compatible_model: str = ""
    compatible_api_key: str = ""
    llm_fallbacks: bool = True
    llm_max_steps: int = 12

    database_url: str = "sqlite:///./risk.db"
    # Источник банковских данных: zip | api | esb. Локальная БД приложения — отдельно.
    data_source: str = "zip"
    bank_zip_path: str = ""
    bank_api_base_url: str = ""
    bank_api_token: str = ""
    bank_api_timeout_seconds: float = 5.0
    bank_api_retries: int = 2
    bank_api_poll_interval_seconds: float = 1.0
    cors_origins: str = "*"
    # Активный пользователь демо — синтетический профиль из материалов хакатона.
    owner_name: str = "Александр"
    owner_client_id: int = 2000000020
    # Зафиксировать «сегодня» для демо (YYYY-MM-DD). Пусто — реальная дата.
    demo_today: str = ""

    # Порог уверенности LLM-классификации: ниже — агент спрашивает пользователя.
    classification_confidence_threshold: float = 0.75

    # --- Второй фактор подтверждения платежей ---
    # Каналы через запятую: telegram,email,sms. Пусто — ни одного (подтверждение недоступно).
    otp_channels: str = "telegram,email"
    otp_ttl_seconds: int = 300
    otp_max_attempts: int = 5
    otp_resend_seconds: int = 60
    # Telegram Bot API. Токен читается только на backend, в ответы и в UI не попадает.
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    # SMTP. Для Gmail нужен app password, не обычный пароль.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_use_tls: bool = True
    owner_email: str = ""
    owner_phone: str = ""
    twilio_account_sid: str = ""
    twilio_api_key_sid: str = ""
    twilio_api_key_secret: str = ""
    twilio_messaging_service_sid: str = ""

    @property
    def otp_channel_list(self) -> list[str]:
        return [c.strip().lower() for c in self.otp_channels.split(",") if c.strip()]

    @property
    def configured_otp_channels(self) -> list[str]:
        """Каналы, для которых реально есть ключи. Код больше нигде не светится."""
        ready: list[str] = []
        for c in self.otp_channel_list:
            if c == "telegram" and self.telegram_bot_token and self.telegram_chat_id:
                ready.append("telegram")
            elif c == "email" and self.smtp_host and self.smtp_user and self.smtp_password and self.owner_email:
                ready.append("email")
            elif c == "sms" and all((
                self.owner_phone, self.twilio_account_sid, self.twilio_api_key_sid,
                self.twilio_api_key_secret, self.twilio_messaging_service_sid,
            )):
                ready.append("sms")
        return ready

    @property
    def compatible_is_local(self) -> bool:
        try:
            return urlsplit(self.compatible_base_url.strip()).hostname in {"localhost", "127.0.0.1", "::1"}
        except ValueError:
            return False

    @property
    def compatible_configured(self) -> bool:
        try:
            url = urlsplit(self.compatible_base_url.strip())
            _ = url.port
        except ValueError:
            return False
        if not self.compatible_model.strip() or not url.hostname or url.username is not None or url.query or url.fragment:
            return False
        if self.compatible_is_local:
            return url.scheme in {"http", "https"}
        return url.scheme == "https" and bool(self.compatible_api_key.strip())

    @property
    def resolved_llm_provider(self) -> str:
        choice = self.llm_provider.strip().lower()
        if choice == "ollama":
            return "ollama"
        if choice == "gemini":
            return "gemini" if self.gemini_api_key else ""
        if choice == "anthropic":
            return "anthropic" if self.anthropic_api_key else ""
        if choice == "openai":
            return "openai" if self.openai_api_key else ""
        if choice == "compatible":
            return "compatible" if self.compatible_configured else ""
        if choice:
            return ""
        # Явный провайдер важнее порядка ключей. Без него сначала OpenAI,
        # затем Anthropic и только потом Gemini (часто блокирует регион).
        if self.openai_api_key:
            return "openai"
        if self.anthropic_api_key:
            return "anthropic"
        return "gemini" if self.gemini_api_key else ""

    @property
    def llm_configured(self) -> bool:
        return bool(self.resolved_llm_provider)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
