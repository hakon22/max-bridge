"""Проверка Telegram WebApp initData.

Тот же алгоритм, что в am-projects
(server/integrations/telegram/services/telegram-miniapp-init-data.service.ts):
HMAC-SHA256 с ключом WebAppData, сверка auth_date и разбор user.
На этом этапе метод нужен HTTP-заготовке Mini App и тестам.
"""

import hashlib
import hmac
import json
from dataclasses import dataclass
from urllib.parse import parse_qsl


class InitDataError(Exception):
    """initData не подписан, протух или в нём нет пользователя."""


@dataclass(frozen=True)
class TelegramWebAppUser:
    """Кусок профиля, который Mini App сможет показать."""

    id: int
    username: str | None
    first_name: str | None
    last_name: str | None


def validate_init_data(
    init_data_raw: str,
    bot_token: str,
    max_age_seconds: int,
    now_ms: int | None = None,
) -> TelegramWebAppUser:
    """Проверяет подпись initData и возвращает пользователя.

    Args:
        init_data_raw: Строка window.Telegram.WebApp.initData.
        bot_token: Токен бота, которым Telegram подписывал данные.
        max_age_seconds: Сколько секунд подпись считается свежей.
        now_ms: Текущее время. В тестах подменяется.

    Returns:
        Профиль из поля user.

    Raises:
        InitDataError: Любая причина, по которой данным нельзя верить.
    """
    raw = (init_data_raw or "").strip()
    if not raw:
        raise InitDataError("initData is required")
    if not bot_token.strip():
        raise InitDataError("Telegram bot token is not configured")

    pairs = parse_qsl(raw, keep_blank_values=True, strict_parsing=False)
    values: dict[str, str] = {}
    for key, value in pairs:
        values.setdefault(key, value)

    _validate_hash(values, bot_token)
    _validate_auth_age(values, max_age_seconds, now_ms if now_ms is not None else _now_ms())
    return _parse_user(values.get("user"))


def _validate_hash(values: dict[str, str], bot_token: str) -> None:
    """Сверяет hash с HMAC от остальных полей.

    Args:
        values: Раскодированные пары initData.
        bot_token: Токен бота.

    Raises:
        InitDataError: Подписи нет или она не сошлась.
    """
    received = values.get("hash")
    if not received:
        raise InitDataError("Missing Telegram hash")

    data_check = "\n".join(f"{key}={values[key]}" for key in sorted(values) if key != "hash")
    secret = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    expected = hmac.new(secret, data_check.encode("utf-8"), hashlib.sha256).hexdigest()
    try:
        expected_bytes = bytes.fromhex(expected)
        received_bytes = bytes.fromhex(received)
    except ValueError as error:
        raise InitDataError("Telegram initData signature is invalid") from error
    if len(expected_bytes) != len(received_bytes) or not hmac.compare_digest(
        expected_bytes,
        received_bytes,
    ):
        raise InitDataError("Telegram initData signature is invalid")


def _validate_auth_age(values: dict[str, str], max_age_seconds: int, now_ms: int) -> None:
    """Отсекает старую и «из будущего» подпись.

    Args:
        values: Раскодированные пары initData.
        max_age_seconds: Допустимый возраст.
        now_ms: Текущее время в миллисекундах.

    Raises:
        InitDataError: auth_date пустой, из будущего или протух.
    """
    raw = values.get("auth_date")
    if raw is None or not raw.isdigit():
        raise InitDataError("Invalid auth_date in initData")
    auth_date = int(raw)
    if auth_date <= 0:
        raise InitDataError("Invalid auth_date in initData")
    now_seconds = now_ms // 1000
    if auth_date > now_seconds + 30:
        raise InitDataError("Telegram auth_date is in the future")
    if now_seconds - auth_date > max_age_seconds:
        raise InitDataError("Telegram initData is expired")


def _parse_user(raw_user: str | None) -> TelegramWebAppUser:
    """Достаёт id и имя из JSON поля user.

    Args:
        raw_user: Строка JSON или None.

    Returns:
        Профиль.

    Raises:
        InitDataError: Поля нет или id не число.
    """
    if not raw_user:
        raise InitDataError("Missing Telegram user in initData")
    try:
        parsed = json.loads(raw_user)
    except json.JSONDecodeError as error:
        raise InitDataError("Invalid Telegram user payload") from error
    if not isinstance(parsed, dict):
        raise InitDataError("Invalid Telegram user payload")
    user_id = parsed.get("id")
    if not isinstance(user_id, int) or user_id <= 0:
        raise InitDataError("Invalid Telegram user id")
    username = parsed.get("username")
    first_name = parsed.get("first_name")
    last_name = parsed.get("last_name")
    return TelegramWebAppUser(
        id=user_id,
        username=username if isinstance(username, str) else None,
        first_name=first_name if isinstance(first_name, str) else None,
        last_name=last_name if isinstance(last_name, str) else None,
    )


def _now_ms() -> int:
    """Текущее время в миллисекундах.

    Returns:
        Unix time в миллисекундах.
    """
    import time

    return int(time.time() * 1000)
