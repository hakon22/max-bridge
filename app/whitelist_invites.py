"""Приглашения по username и уведомления о выдаче доступа."""

from dataclasses import dataclass

from aiogram import Bot

from app.models import PendingInvite
from app.repository import Repository
from app.telegram_username import normalize_telegram_username


@dataclass(frozen=True)
class PendingInviteClaim:
    """Результат срабатывания отложенного приглашения."""

    invite: PendingInvite


async def claim_pending_invite(
    repository: Repository,
    *,
    telegram_id: int,
    username: str | None,
) -> PendingInviteClaim | None:
    """Выдаёт доступ, если username есть в отложенных приглашениях.

    Args:
        repository: Репозиторий.
        telegram_id: Кто нажал /start или открыл Mini App.
        username: username из Telegram.

    Returns:
        Запись приглашения или None.
    """
    if not username:
        return None
    key = normalize_telegram_username(username)
    if not key:
        return None
    invite = await repository.take_pending_invite(key)
    if invite is None:
        return None
    await repository.allow_user(telegram_id)
    return PendingInviteClaim(invite=invite)


async def notify_pending_invite_fulfilled(
    bot: Bot | None,
    *,
    user_telegram_id: int,
    user_username: str | None,
    invite: PendingInvite,
) -> None:
    """Пишет пользователю и администратору, что доступ открыт.

    Args:
        bot: Бот или None, если ещё не поднят.
        user_telegram_id: Кому выдали доступ.
        user_username: Текущий @username.
        invite: Снятое приглашение.
    """
    if bot is None:
        return
    at_user = f"@{user_username}" if user_username else str(user_telegram_id)
    await bot.send_message(
        user_telegram_id,
        "Вам открыт доступ к боту. Нажмите /start, чтобы продолжить.",
    )
    invited_for = f"@{invite.username_lower}"
    await bot.send_message(
        invite.invited_by_telegram_id,
        f"{at_user} ({user_telegram_id}) вошёл по приглашению {invited_for}.",
    )
