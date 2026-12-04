"""Сообщения, которые уходят не в ответ на конкретный апдейт, а по ходу входа в MAX."""

from aiogram import Bot
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import BaseStorage, StorageKey

from app.bot.states import LinkingStates
from app.constants import HISTORY_IMPORT_LIMIT
from app.phone import mask_phone


class UserNotifier:
    """Пишет человеку о пароле, успехе и обрыве сессии."""

    def __init__(self, bot: Bot, storage: BaseStorage, bot_id: int) -> None:
        """Запоминает бота и хранилище шагов.

        Args:
            bot: Бот.
            storage: Общее хранилище FSM.
            bot_id: id бота для ключа хранилища.
        """
        self._bot = bot
        self._storage = storage
        self._bot_id = bot_id
        self._tag = "UserNotifier"

    async def password_required(self, telegram_id: int, hint: str | None) -> None:
        """Просит пароль 2FA.

        Args:
            telegram_id: Кому.
            hint: Подсказка MAX.
        """
        await self._set_state(telegram_id, LinkingStates.password.state)
        text = "MAX просит пароль двухфакторной защиты. Пришлите его следующим сообщением."
        if hint:
            text += f"\nПодсказка: {hint}"
        await self._bot.send_message(telegram_id, text)

    async def link_succeeded(self, telegram_id: int, phone: str, forum_bound: bool) -> None:
        """Говорит, что аккаунт подключён.

        Args:
            telegram_id: Кому.
            phone: Номер.
            forum_bound: Привязана ли группа.
        """
        await self._set_state(telegram_id, None)
        lines = [f"MAX {mask_phone(phone)} подключён."]
        if forum_bound:
            lines.append("Новые сообщения будут приходить в темы вашей группы.")
        else:
            lines.append(
                "Дальше нужна группа-форум. Создайте супергруппу, включите темы, "
                "добавьте бота администратором с правом управлять темами и напишите там /bind."
            )
        await self._bot.send_message(telegram_id, "\n".join(lines))

    async def history_import_started(self, telegram_id: int) -> None:
        """Говорит, что в темы пойдут последние сообщения.

        Args:
            telegram_id: Кому.
        """
        await self._bot.send_message(
            telegram_id,
            f"Загружаю последние {HISTORY_IMPORT_LIMIT} сообщений из каждого чата MAX. "
            "На время загрузки уведомления выключены.",
        )

    async def history_import_finished(self, telegram_id: int) -> None:
        """Говорит, что выгрузка истории закончилась.

        Args:
            telegram_id: Кому.
        """
        await self._bot.send_message(telegram_id, "История загружена.")

    async def code_wait_expired(self, telegram_id: int) -> None:
        """Говорит, что код или пароль не дождались.

        Args:
            telegram_id: Кому.
        """
        await self._set_state(telegram_id, None)
        await self._bot.send_message(
            telegram_id,
            "Время ожидания кода истекло. Напишите /link, чтобы начать снова.",
        )

    async def two_factor_required(self, telegram_id: int) -> None:
        """Говорит, что MAX не пускает, пока в официальном приложении нет пароля.

        Args:
            telegram_id: Кому.
        """
        await self._set_state(telegram_id, None)
        await self._bot.send_message(
            telegram_id,
            "Вход в MAX ограничен. Включите двухфакторную защиту (пароль) "
            "в официальном приложении MAX и снова напишите /link.",
        )

    async def link_failed(self, telegram_id: int) -> None:
        """Говорит, что войти не удалось.

        Args:
            telegram_id: Кому.
        """
        await self._set_state(telegram_id, None)
        await self._bot.send_message(
            telegram_id,
            "Не получилось войти в MAX. Проверьте номер и код. /link чтобы начать снова.",
        )

    async def session_lost(self, telegram_id: int) -> None:
        """Говорит, что сессия оборвалась.

        Args:
            telegram_id: Кому.
        """
        await self._set_state(telegram_id, None)
        await self._bot.send_message(
            telegram_id,
            "Сессия MAX прервалась. Привяжите аккаунт заново: /link.",
        )

    async def _set_state(self, telegram_id: int, state: str | None) -> None:
        """Меняет шаг диалога в личке.

        Args:
            telegram_id: Пользователь. В личке это же id чата.
            state: Имя состояния или None, чтобы сбросить.
        """
        key = StorageKey(bot_id=self._bot_id, chat_id=telegram_id, user_id=telegram_id)
        context = FSMContext(storage=self._storage, key=key)
        await context.set_state(state)
