"""Кто имеет право писать боту.

Администратор задан в окружении и проходит всегда.
Остальные — только пока их строка в белом списке не помечена удалённой.
Чужим бот не отвечает.
"""

from enum import StrEnum


class AccessDecision(StrEnum):
    """Решение по Telegram ID."""

    ADMIN = "ADMIN"
    ALLOWED = "ALLOWED"
    IGNORED = "IGNORED"


def decide_access(
    telegram_id: int,
    admin_id: int,
    is_active_member: bool,
) -> AccessDecision:
    """Решает, пускать ли человека к боту.

    Args:
        telegram_id: Кто написал.
        admin_id: TELEGRAM_ADMIN_ID.
        is_active_member: Есть ли живая строка в белом списке.

    Returns:
        ADMIN, ALLOWED или IGNORED.
    """
    if telegram_id == admin_id:
        return AccessDecision.ADMIN
    if is_active_member:
        return AccessDecision.ALLOWED
    return AccessDecision.IGNORED
