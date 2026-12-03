"""Настройки процесса. Всё, что отличается между машинами, приходит из окружения."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Параметры сервиса.

    Имена полей совпадают с переменными окружения: database_url читает DATABASE_URL.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    port: int = 3020
    environment: str = "development"
    database_url: str
    telegram_bot_token: str = ""
    telegram_admin_id: int = 1332044796
    session_encryption_key: str = ""
    telegram_webhook_url: str = ""
    telegram_webhook_secret: str = ""
    telegram_web_app_url: str = ""
    init_data_max_age_seconds: int = 1800
    media_cache_dir: str = "/tmp/max-bridge-media"
    catch_up_limit: int = 100
    log_level: str = "INFO"
    log_dir: str = "/srv/logs"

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
    """
    return Settings()
