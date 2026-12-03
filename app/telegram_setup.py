"""Как принимать апдейты Telegram и через какой прокси ходить в Bot API.

Режим как в am-projects: development — long polling, production — webhook.
Прокси включается только когда заданы PROXY_USER, PROXY_PASS и PROXY_HOST сразу.
"""

from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import quote

from app.config import Settings, SettingsError


class TelegramReceiveMode(StrEnum):
    """Откуда процесс забирает апдейты."""

    POLLING = "POLLING"
    WEBHOOK = "WEBHOOK"


@dataclass(frozen=True)
class TelegramStartup:
    """Решение, принятое до создания бота."""

    mode: TelegramReceiveMode
    webhook_url: str
    webhook_secret: str
    proxy_url: str | None


def prepare_telegram_startup(settings: Settings) -> TelegramStartup:
    """Выбирает polling или webhook и адрес прокси.

    В development webhook не ставится, даже если URL заполнен.
    В production без URL или секрета процесс запускать нельзя.

    Args:
        settings: Окружение.

    Returns:
        Режим, параметры webhook и прокси.

    Raises:
        SettingsError: Production без TELEGRAM_WEBHOOK_URL или TELEGRAM_WEBHOOK_SECRET.
    """
    proxy = proxy_url(settings.proxy_user, settings.proxy_pass, settings.proxy_host)
    if not settings.is_production():
        return TelegramStartup(TelegramReceiveMode.POLLING, "", "", proxy)
    url, secret = production_webhook(
        settings.telegram_webhook_url,
        settings.telegram_webhook_secret,
    )
    return TelegramStartup(TelegramReceiveMode.WEBHOOK, url, secret, proxy)


def production_webhook(url: str, secret: str) -> tuple[str, str]:
    """Проверяет пару, без которой setWebhook в production не вызывается.

    Args:
        url: TELEGRAM_WEBHOOK_URL.
        secret: TELEGRAM_WEBHOOK_SECRET.

    Returns:
        Обрезанные URL и секрет.

    Raises:
        SettingsError: Пустой URL или пустой секрет.
    """
    cleaned_url = url.strip()
    cleaned_secret = secret.strip()
    if not cleaned_url:
        raise SettingsError(
            "В production нужен TELEGRAM_WEBHOOK_URL. "
            "Локально поставьте ENVIRONMENT=development: там webhook не используется."
        )
    if not cleaned_secret:
        raise SettingsError(
            "В production нужен TELEGRAM_WEBHOOK_SECRET. "
            "Им проверяется заголовок X-Telegram-Bot-Api-Secret-Token."
        )
    return cleaned_url, cleaned_secret


def proxy_url(user: str, password: str, host: str) -> str | None:
    """Собирает HTTPS-прокси, если заполнены все три части.

    Одна или две части из трёх прокси не включают: так же делает
    telegram-proxy.service в am-projects.

    Args:
        user: PROXY_USER.
        password: PROXY_PASS.
        host: PROXY_HOST, хост или хост:порт.

    Returns:
        URL вида https://user:pass@host или None.
    """
    cleaned_user = user.strip()
    cleaned_password = password.strip()
    cleaned_host = host.strip()
    if not cleaned_user or not cleaned_password or not cleaned_host:
        return None
    user_part = quote(cleaned_user, safe="")
    password_part = quote(cleaned_password, safe="")
    return f"https://{user_part}:{password_part}@{cleaned_host}"


def http_bind_host(settings: Settings) -> str:
    """Адрес, на котором слушает локальный uvicorn.

    В production всегда все интерфейсы. В development берётся DEV_BIND_HOST,
    как DEV_BIND_HOST у am-projects.

    Args:
        settings: Окружение.

    Returns:
        Хост для uvicorn.
    """
    if settings.is_production():
        return "0.0.0.0"
    host = settings.dev_bind_host.strip()
    return host or "0.0.0.0"
