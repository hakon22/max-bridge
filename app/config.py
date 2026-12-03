"""Настройки процесса. Всё, что отличается между машинами, приходит из окружения."""

from functools import lru_cache

from pydantic import ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class SettingsError(RuntimeError):
    """Процесс нельзя запустить: в окружении не хватает обязательного значения."""


class Settings(BaseSettings):
    """Параметры сервиса.

    Имена полей совпадают с переменными окружения: database_url читает DATABASE_URL.
    TELEGRAM_ADMIN_ID обязателен, значения по умолчанию у него нет.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    port: int = 3020
    environment: str = "development"
    database_url: str
    telegram_bot_token: str = ""
    telegram_admin_id: int
    session_encryption_key: str = ""
    telegram_webhook_url: str = ""
    telegram_webhook_secret: str = ""
    proxy_user: str = ""
    proxy_pass: str = ""
    proxy_host: str = ""
    dev_bind_host: str = "0.0.0.0"
    dev_lan_host: str = ""
    telegram_web_app_url: str = ""
    init_data_max_age_seconds: int = 1800
    media_cache_dir: str = "/tmp/max-bridge-media"
    catch_up_limit: int = 100
    log_level: str = "INFO"
    log_dir: str = "/srv/logs"

    @field_validator("telegram_admin_id")
    @classmethod
    def require_admin_id(cls, value: int) -> int:
        """Не принимает нулевой и отрицательный идентификатор.

        Args:
            value: Число из TELEGRAM_ADMIN_ID.

        Returns:
            Тот же идентификатор, если он положительный.

        Raises:
            ValueError: Идентификатор не положительный.
        """
        if value <= 0:
            raise ValueError("TELEGRAM_ADMIN_ID должен быть положительным числом")
        return value

    def async_database_url(self) -> str:
        """Возвращает DATABASE_URL с драйвером asyncpg.

        Returns:
            Строка подключения SQLAlchemy.
        """
        url = self.database_url.strip()
        if url.startswith("postgresql+asyncpg://"):
            return url
        if url.startswith("postgresql+psycopg://"):
            return "postgresql+asyncpg://" + url.removeprefix("postgresql+psycopg://")
        if url.startswith("postgresql://"):
            return "postgresql+asyncpg://" + url.removeprefix("postgresql://")
        if url.startswith("postgres://"):
            return "postgresql+asyncpg://" + url.removeprefix("postgres://")
        return url

    def is_production(self) -> bool:
        """True, когда процесс запущен на сервере, а не на машине разработчика.

        Returns:
            Признак боевого окружения.
        """
        return self.environment.strip().lower() == "production"


@lru_cache
def get_settings() -> Settings:
    """Читает настройки один раз за процесс.

    Returns:
        Заполненный объект настроек.

    Raises:
        SettingsError: TELEGRAM_ADMIN_ID не задан или это не положительное число.
    """
    try:
        return Settings()
    except ValidationError as error:
        admin_errors = [
            item for item in error.errors() if "telegram_admin_id" in item.get("loc", ())
        ]
        if not admin_errors:
            raise
        if all(item.get("type") == "missing" for item in admin_errors):
            raise SettingsError(
                "Не задан TELEGRAM_ADMIN_ID. Укажите числовой Telegram ID администратора."
            ) from error
        raise SettingsError("TELEGRAM_ADMIN_ID должен быть положительным числом.") from error
