"""Выбор источника банковских данных по DATA_SOURCE."""
from functools import lru_cache
from pathlib import Path

from ..config import Settings, get_settings
from ..errors import ValidationFailed
from .api_source import BankApiDataProvider
from .contract import BankDataProvider
from .zip_source import ZipDataProvider


@lru_cache
def _build(source: str, zip_path: str, api_base: str, api_token: str,
           timeout: float, retries: int) -> BankDataProvider:
    if source == "zip":
        return ZipDataProvider(zip_path)
    if source == "api":
        if not api_base:
            raise ValidationFailed("DATA_SOURCE=api, но BANK_API_BASE_URL не задан")
        return BankApiDataProvider(Settings(
            bank_api_base_url=api_base, bank_api_token=api_token,
            bank_api_timeout_seconds=timeout, bank_api_retries=retries,
        ))
    if source == "esb":
        # Заготовка под шину банка: тот же контракт, другой транспорт.
        raise ValidationFailed("ESB-провайдер ещё не подключён. Используйте zip или api.")
    raise ValidationFailed(f"Неизвестный DATA_SOURCE: {source}")


def get_provider(settings: Settings | None = None) -> BankDataProvider:
    settings = settings or get_settings()
    source = settings.data_source.strip().lower()
    zip_path = settings.bank_zip_path.strip() or str(
        Path(__file__).resolve().parents[2] / "data" / "bank_demo.zip"
    )
    return _build(source, zip_path, settings.bank_api_base_url.strip(),
                  settings.bank_api_token.strip(), settings.bank_api_timeout_seconds,
                  settings.bank_api_retries)
