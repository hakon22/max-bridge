"""Правила username Telegram для белого списка."""

import re
from dataclasses import dataclass
from enum import StrEnum


class WhitelistTargetKind(StrEnum):
    """Что администратор передал в /allow или /deny."""

    TELEGRAM_ID = "TELEGRAM_ID"
    USERNAME = "USERNAME"
    INVALID = "INVALID"


@dataclass(frozen=True)
class WhitelistTarget:
    """Разобранный аргумент команды белого списка."""

    kind: WhitelistTargetKind
    telegram_id: int | None = None
    username_lower: str | None = None


_USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{5,32}$")


def normalize_telegram_username(raw: str) -> str:
    """Убирает @ и приводит к нижнему регистру.

    Args:
        raw: Строка из Telegram или команды.

    Returns:
        Username без собаки, в нижнем регистре.
    """
    return raw.strip().lstrip("@").lower()


def is_valid_telegram_username(username: str) -> bool:
    """Проверяет длину и символы username.

    Args:
        username: Уже без ведущей @.

    Returns:
        True, если формат подходит.
    """
    return bool(_USERNAME_RE.fullmatch(username))


def parse_whitelist_target(raw_value: str) -> WhitelistTarget:
    """Разбирает аргумент /allow и /deny.

    Args:
        raw_value: Текст после команды или сообщение из кнопки.

    Returns:
        Цель по id, username или INVALID.
    """
    text = (raw_value or "").strip()
    if not text:
        return WhitelistTarget(kind=WhitelistTargetKind.INVALID)

    if text.isdigit():
        value = int(text)
        if value > 0:
            return WhitelistTarget(
                kind=WhitelistTargetKind.TELEGRAM_ID,
                telegram_id=value,
            )

    candidate = text.lstrip("@")
    if is_valid_telegram_username(candidate):
        return WhitelistTarget(
            kind=WhitelistTargetKind.USERNAME,
            username_lower=normalize_telegram_username(candidate),
        )
    return WhitelistTarget(kind=WhitelistTargetKind.INVALID)


def storage_username(raw: str | None) -> tuple[str | None, str | None]:
    """Готовит пару для колонок username и username_lower.

    Args:
        raw: username от Telegram без @.

    Returns:
        Нормализованный username и ключ поиска, или оба None.
    """
    if not raw:
        return None, None
    cleaned = raw.strip().lstrip("@")
    if not cleaned:
        return None, None
    lowered = cleaned.lower()
    return lowered, lowered
