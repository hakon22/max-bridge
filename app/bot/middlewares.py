"""Пропускает только белый список. Остальным бот молчит."""

from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, User

from app.access import AccessDecision, decide_access
from app.context import AppContext


class WhitelistMiddleware(BaseMiddleware):
    """Режет апдейты до обработчиков."""

    def __init__(self, context: AppContext) -> None:
        """Сохраняет доступ к базе и id администратора.

        Args:
            context: Общие объекты процесса.
        """
        self._context = context

    async def __call__(
        self,
        handler,
        event: TelegramObject,
        data: dict[str, Any],
    ):
        """Проверяет отправителя.

        Args:
            handler: Следующий обработчик.
            event: Апдейт.
            data: Данные aiogram.

        Returns:
            Результат обработчика или None, если человека нет в списке.
        """
        user: User | None = data.get("event_from_user")
        if user is None or user.is_bot:
            return await handler(event, data)

        member = await self._context.repository.is_active_member(user.id)
        decision = decide_access(
            user.id,
            self._context.settings.telegram_admin_id,
            member,
        )
        if decision == AccessDecision.IGNORED:
            return None

        await self._context.repository.save_profile(
            user.id,
            user.username,
            user.first_name,
            user.last_name,
            as_admin=decision == AccessDecision.ADMIN,
        )
        data["access"] = decision
        return await handler(event, data)
