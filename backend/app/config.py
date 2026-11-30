"""Настройки приложения. Читаются из переменных окружения и backend/.env."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Провайдер LLM: anthropic | gemini. Пусто — выбирается по заданному ключу.
    llm_provider: str = ""
    anthropic_api_key: str = ""
    llm_model: str = "claude-opus-5-5"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    llm_fallbacks: bool = True
    llm_max_steps: int = 12

    database_url: str = "sqlite:///./vadarod.db"
    cors_origins: str = "*"
    owner_name: str = "Ян"
    # Зафиксировать «сегодня» для демо (YYYY-MM-DD). Пусто — реальная дата.
    demo_today: str = ""

    # Порог уверенности LLM-классификации: ниже — агент спрашивает пользователя.
    classification_confidence_threshold: float = 0.75

    @property
    def resolved_llm_provider(self) -> str:
        """anthropic | gemini | "" (не настроен)."""
        choice = self.llm_provider.strip().lower()
        if choice == "gemini":
            return "gemini" if self.gemini_api_key else ""
        if choice == "anthropic":
            return "anthropic" if self.anthropic_api_key else ""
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
