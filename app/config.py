"""Настройки процесса. Всё, что отличается между машинами, приходит из окружения."""

import os
import shutil
from functools import lru_cache
from pathlib import Path
from tempfile import gettempdir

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
    telegram_sdk_cache_dir: Path = Path(gettempdir()) / "max-bridge-telegram-sdk"
    init_data_max_age_seconds: int = 1800
    media_cache_dir: str = "/tmp/max-bridge-media"
    ffmpeg_path: str = ""
    log_level: str = "INFO"
    log_dir: str = "/srv/logs"
    # Кадр ответа MAX. native — как шлёт PyMax. Остальное: no_chat, chat0,
    # chat_dialog, top, msgid_str. Меняется перезапуском, без правки кода.
    max_reply_link_variant: str = "native"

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

    def ffmpeg_binary(self) -> str:
        """Исполняемый файл ffmpeg одним аргументом, без разбиения по пробелам.

        Returns:
            Путь к файлу или имя ffmpeg из PATH.
        """
        return resolve_ffmpeg_binary(self.ffmpeg_path)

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


def resolve_ffmpeg_binary(raw: str) -> str:
    """Путь к ffmpeg: сам файл, каталог с ним или имя из PATH.

    Args:
        raw: Значение FFMPEG_PATH. Пустая строка означает имя ffmpeg.

    Returns:
        Один аргумент командной строки. Пробелы остаются внутри пути.
    """
    text = _unwrap_quotes(raw.strip())
    if not text:
        return "ffmpeg"
    candidate = Path(text)
    try:
        if candidate.is_file():
            return str(candidate)
        if candidate.is_dir():
            return str(_binary_in_directory(candidate))
    except OSError:
        pass
    return _binary_from_text(text)


def configured_ffmpeg_binary() -> str:
    """Берёт путь из уже прочитанных настроек.

    Returns:
        Исполняемый файл ffmpeg для текущего процесса.
    """
    try:
        return get_settings().ffmpeg_binary()
    except (SettingsError, ValidationError):
        return resolve_ffmpeg_binary(os.environ.get("FFMPEG_PATH", ""))


_ffmpeg_missing_logged = False


def warn_missing_ffmpeg(settings: Settings) -> None:
    """Один раз предупреждает, если файл ffmpeg не находится.

    Args:
        settings: Откуда взят путь.
    """
    global _ffmpeg_missing_logged
    if _ffmpeg_missing_logged:
        return
    binary = settings.ffmpeg_binary()
    if shutil.which(binary) is not None:
        return
    _ffmpeg_missing_logged = True
    from app.logging import log

    log.warning("Server", "ffmpeg не найден, голосовые не перекодируются", binary)


def _unwrap_quotes(text: str) -> str:
    """Снимает одну пару кавычек вокруг пути.

    Args:
        text: Уже обрезанная строка.

    Returns:
        Путь без внешней пары кавычек.
    """
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {'"', "'"}:
        return text[1:-1].strip()
    return text


def _looks_windows(text: str) -> bool:
    """Путь Windows: обратный слэш или буква диска.

    Args:
        text: Исходная строка пути.

    Returns:
        True для вида C:\\... и C:/....
    """
    if "\\" in text:
        return True
    return len(text) >= 2 and text[0].isalpha() and text[1] == ":"


def _binary_from_text(text: str) -> str:
    """Дописывает имя файла, если строка указывает на каталог.

    Args:
        text: Путь, которого нет на этой машине или который ещё не проверен.

    Returns:
        Файл ffmpeg. Каталог Windows дополняется ffmpeg.exe.
    """
    leaf = text.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1].lower()
    if leaf in {"ffmpeg", "ffmpeg.exe"}:
        return text
    name = "ffmpeg.exe" if _looks_windows(text) else "ffmpeg"
    separator = "\\" if "\\" in text else "/"
    return f"{text.rstrip('\\/')}{separator}{name}"


def _binary_in_directory(directory: Path) -> Path:
    """Выбирает файл внутри каталога.

    Args:
        directory: Каталог, который уже существует.

    Returns:
        ffmpeg.exe на Windows и там, где лежит только он, иначе ffmpeg.
    """
    if os.name == "nt":
        return directory / "ffmpeg.exe"
    windows_exe = directory / "ffmpeg.exe"
    plain = directory / "ffmpeg"
    if windows_exe.is_file() and not plain.is_file():
        return windows_exe
    return plain
