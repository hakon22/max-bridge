"""Команды бота и пересылка ответов из тем."""

from aiogram import F, Router
from aiogram.enums import ChatMemberStatus
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    ChatMemberUpdated,
    Message,
)

from app.access import AccessDecision
from app.bot.keyboards import app_open_keyboard, unlink_keyboard, whitelist_keyboard
from app.bot.links import forum_topic_link, private_command_reply
from app.bot.states import LinkingStates, WhitelistStates
from app.constants import GENERAL_TOPIC_ID
from app.context import AppContext
from app.delivery.bridge import DialogFailure
from app.logging import log
from app.max_runtime.manager import LinkFailure
from app.models import MaxAccountStatus, UserRole
from app.phone import is_sms_code, mask_phone, normalize_phone
from app.telegram_username import WhitelistTargetKind, parse_whitelist_target


async def forget_secret_message(message: Message) -> None:
    """Стирает код или пароль из личного чата сразу после прочтения.

    Номер телефона не трогает. Текст сообщения в лог не попадает.

    Args:
        message: Сообщение человека с кодом или паролем.
    """
    try:
        await message.delete()
    except Exception as error:
        log.warning("Bot", "секретное сообщение не стёрлось", type(error).__name__)


_PRIVATE_COMMANDS = (
    "start",
    "app",
    "link",
    "unlink",
    "status",
    "cancel",
    "new",
    "whitelist",
    "allow",
    "deny",
)

_LINK_FAILURE = {
    LinkFailure.ALREADY: "MAX уже подключён. Сначала /unlink, если нужен другой номер.",
    LinkFailure.PHONE_TAKEN: "Этот номер уже привязан к другому Telegram.",
    LinkFailure.AUTH_FAILED: "MAX не принял запрос SMS. Проверьте номер и напишите /link ещё раз.",
    LinkFailure.TIMEOUT: "MAX долго не запрашивает SMS. Напишите /link ещё раз.",
}

_DIALOG_FAILURE = {
    DialogFailure.NOT_IN_MAX: "Этого номера нет в MAX.",
    DialogFailure.NOT_READY: "Клиент MAX ещё поднимается или сессия оборвалась. /status",
    DialogFailure.FAILED: "Не получилось открыть диалог. Попробуйте ещё раз.",
}


class PrivateHandlers:
    """Личка: доступ, привязка номера, статус."""

    def __init__(self, context: AppContext) -> None:
        """Сохраняет общий контекст.

        Args:
            context: Репозиторий, менеджер MAX и настройки.
        """
        self._context = context
        self._tag = "PrivateHandlers"

    def register(self, router: Router) -> None:
        """Регистрирует обработчики. Команды идут раньше шагов диалога.

        Args:
            router: Роутер личных сообщений.
        """
        router.message.register(self.cancel, Command("cancel"))
        router.message.register(self.start, CommandStart())
        router.message.register(self.open_app, Command("app"))
        router.message.register(self.link, Command("link"))
        router.message.register(self.new_dialog, Command("new"))
        router.message.register(self.status, Command("status"))
        router.message.register(self.unlink, Command("unlink"))
        router.message.register(self.whitelist, Command("whitelist"))
        router.message.register(self.allow, Command("allow"))
        router.message.register(self.deny, Command("deny"))
        router.message.register(self.on_phone, LinkingStates.phone)
        router.message.register(self.on_code, LinkingStates.code)
        router.message.register(self.on_password, LinkingStates.password)
        router.message.register(self.on_add_id, WhitelistStates.adding)
        router.message.register(self.on_remove_id, WhitelistStates.removing)
        router.message.register(self.fallback, StateFilter(None))
        router.callback_query.register(self.on_whitelist_action, F.data.startswith("whitelist:"))
        router.callback_query.register(self.on_unlink_action, F.data.startswith("unlink:"))

    async def cancel(self, message: Message, state: FSMContext) -> None:
        """Сбрасывает текущий шаг.

        Args:
            message: Команда /cancel.
            state: Текущий шаг.
        """
        manager = self._context.max_manager
        if manager is not None and message.from_user is not None:
            await manager.cancel_link(message.from_user.id)
        await state.clear()
        await message.answer(
            "Отменил. /link чтобы начать привязку заново, /status — посмотреть состояние."
        )

    async def start(self, message: Message, state: FSMContext, access: AccessDecision) -> None:
        """Приветствует и, если MAX не привязан, просит номер.

        Args:
            message: Команда /start.
            state: Шаг диалога.
            access: Решение белого списка.
        """
        await state.clear()
        account = await self._account(message)
        if account is None or account.status != MaxAccountStatus.ACTIVE:
            await state.set_state(LinkingStates.phone)
            await message.answer(
                "Пришлите номер MAX, с которого приходят сообщения.\n"
                "Можно контактом или текстом, например +79991234567."
            )
            return
        await message.answer(await self._status_text(message))
        if access == AccessDecision.ADMIN:
            await message.answer("Белый список:", reply_markup=whitelist_keyboard())

    async def open_app(self, message: Message) -> None:
        """Кнопка, которая открывает Mini App.

        Args:
            message: Команда /app.
        """
        url = self._context.settings.telegram_web_app_url.strip()
        if not url:
            await message.answer("Mini App ещё не включён.")
            return
        username = None
        if message.bot is not None:
            me = await message.bot.get_me()
            username = me.username
        keyboard = app_open_keyboard(url, username)
        try:
            await message.answer("Чаты MAX.", reply_markup=keyboard)
        except TelegramBadRequest as error:
            log.warning(self._tag, "кнопка чатов не отправилась", error)
            await message.answer("Кнопка чатов не отправилась. Откройте Mini App из меню бота.")

    async def link(self, message: Message, state: FSMContext) -> None:
        """Начинает привязку или просит сначала отвязать текущий номер.

        Args:
            message: Команда /link.
            state: Шаг диалога.
        """
        account = await self._account(message)
        if account is not None and account.status == MaxAccountStatus.ACTIVE:
            await message.answer("Номер уже подключён. Сначала /unlink.")
            return
        await state.set_state(LinkingStates.phone)
        await message.answer("Пришлите номер MAX. Пример: +79991234567. /cancel — отмена.")

    async def new_dialog(self, message: Message, command: CommandObject) -> None:
        """Открывает диалог MAX по номеру и даёт ссылку на тему.

        Args:
            message: Команда /new.
            command: Номер после команды.
        """
        phone = normalize_phone(command.args or "")
        if phone is None:
            await message.answer("Не похоже на номер. Пример: /new +79991234567")
            return
        user = await self._user(message)
        if user is None:
            return
        if user.forum_chat_id is None:
            await message.answer(
                "Сначала привяжите группу-форум. Создайте супергруппу, включите темы "
                "и напишите там /bind."
            )
            return
        account = await self._context.repository.get_max_account_by_user_id(user.id)
        if account is None or account.status != MaxAccountStatus.ACTIVE:
            await message.answer("Сначала привяжите MAX: /link")
            return
        manager = self._context.max_manager
        bridge = self._context.bridge
        if manager is None or bridge is None:
            await message.answer("Сервис ещё поднимается. Напишите /new через минуту.")
            return
        run = manager.run_for(account.id)
        if run is None:
            await message.answer("Клиент MAX ещё поднимается или сессия оборвалась. /status")
            return
        await message.answer("Ищу этот номер в MAX…")
        async with run.lock:
            opened = await bridge.open_dialog(run.client, account.id, user.forum_chat_id, phone)
        if not opened.ok:
            failure = opened.failure or DialogFailure.FAILED
            await message.answer(_DIALOG_FAILURE[failure])
            return
        link = forum_topic_link(user.forum_chat_id, opened.topic_id or 0)
        title = opened.title or "диалог"
        lines = [f"Диалог «{title}» открыт.", link, "Ответ в этой теме уходит этому человеку."]
        if opened.imported:
            lines.insert(1, "Последние сообщения уже в теме.")
        await message.answer("\n".join(lines))

    async def status(self, message: Message) -> None:
        """Показывает, привязаны ли MAX и форум.

        Args:
            message: Команда /status.
        """
        await message.answer(await self._status_text(message))

    async def unlink(self, message: Message) -> None:
        """Просит подтвердить отвязку.

        Args:
            message: Команда /unlink.
        """
        account = await self._account(message)
        if account is None:
            await message.answer("MAX ещё не привязан.")
            return
        await message.answer(
            f"Отвязать {mask_phone(account.phone)}? Сессию придётся вводить заново.",
            reply_markup=unlink_keyboard(),
        )

    async def whitelist(self, message: Message, access: AccessDecision) -> None:
        """Открывает кнопки белого списка.

        Args:
            message: Команда /whitelist.
            access: Роль.
        """
        if access != AccessDecision.ADMIN:
            await message.answer("Команда только для администратора.")
            return
        await message.answer("Белый список:", reply_markup=whitelist_keyboard())

    async def allow(self, message: Message, command: CommandObject, access: AccessDecision) -> None:
        """Добавляет Telegram ID или @username.

        Args:
            message: Команда /allow.
            command: Аргументы.
            access: Роль.
        """
        if access != AccessDecision.ADMIN:
            await message.answer("Команда только для администратора.")
            return
        target = parse_whitelist_target(command.args or "")
        if target.kind == WhitelistTargetKind.INVALID:
            await message.answer(
                "Нужен Telegram ID или username: /allow 123456789 или /allow @name"
            )
            return
        await self._allow_target(message, target)

    async def deny(self, message: Message, command: CommandObject, access: AccessDecision) -> None:
        """Убирает Telegram ID, @username или отложенное приглашение.

        Args:
            message: Команда /deny.
            command: Аргументы.
            access: Роль.
        """
        if access != AccessDecision.ADMIN:
            await message.answer("Команда только для администратора.")
            return
        target = parse_whitelist_target(command.args or "")
        if target.kind == WhitelistTargetKind.INVALID:
            await message.answer("Нужен Telegram ID или username: /deny 123456789 или /deny @name")
            return
        await self._deny_target(message, target)

    async def on_phone(self, message: Message, state: FSMContext) -> None:
        """Принимает номер и просит MAX отправить SMS.

        Args:
            message: Номер текстом или контактом.
            state: Шаг phone.
        """
        raw = message.contact.phone_number if message.contact else (message.text or "")
        phone = normalize_phone(raw)
        if phone is None:
            await message.answer("Не похоже на номер. Пример: +79991234567")
            return
        user = await self._user(message)
        manager = self._context.max_manager
        if user is None or manager is None:
            await message.answer("Сервис ещё поднимается. Напишите /link через минуту.")
            return
        result = await manager.begin_link(message.from_user.id, user.id, phone)  # type: ignore[union-attr]
        if not result.ok:
            await state.clear()
            failure = result.failure or LinkFailure.AUTH_FAILED
            await message.answer(_LINK_FAILURE[failure])
            return
        await state.set_state(LinkingStates.code)
        await message.answer("Код из SMS пришлите сюда одним сообщением. /cancel — отмена.")

    async def on_code(self, message: Message, state: FSMContext) -> None:
        """Передаёт код входу в MAX.

        Args:
            message: Сообщение с кодом.
            state: Шаг code.
        """
        text = (message.text or "").strip()
        if not is_sms_code(text):
            await message.answer("Жду код из 4–8 цифр.")
            return
        await forget_secret_message(message)
        manager = self._context.max_manager
        accepted = (
            manager is not None
            and message.from_user is not None
            and manager.submit_code(message.from_user.id, text)
        )
        if not accepted:
            await state.clear()
            await message.answer("Сейчас код не жду. /link чтобы начать снова.")
            return
        await message.answer("Проверяю код…")

    async def on_password(self, message: Message, state: FSMContext) -> None:
        """Передаёт пароль 2FA.

        Args:
            message: Пароль.
            state: Шаг password.
        """
        password = (message.text or "").strip()
        if not password:
            await message.answer("Пришлите пароль текстом.")
            return
        await forget_secret_message(message)
        manager = self._context.max_manager
        if (
            manager is None
            or message.from_user is None
            or not manager.submit_password(message.from_user.id, password)
        ):
            await state.clear()
            await message.answer("Сейчас пароль не жду. /link чтобы начать снова.")
            return
        await message.answer("Проверяю пароль…")

    async def on_add_id(self, message: Message, state: FSMContext, access: AccessDecision) -> None:
        """Добавляет id, который админ прислал после кнопки.

        Args:
            message: Сообщение с id.
            state: Шаг adding.
            access: Роль.
        """
        if access != AccessDecision.ADMIN:
            await state.clear()
            return
        target = parse_whitelist_target(message.text or "")
        if target.kind == WhitelistTargetKind.INVALID:
            await message.answer("Нужен Telegram ID или @username, 5–32 символа: a-z, 0-9, _")
            return
        await self._allow_target(message, target)
        await state.clear()

    async def on_remove_id(
        self,
        message: Message,
        state: FSMContext,
        access: AccessDecision,
    ) -> None:
        """Удаляет id, который админ прислал после кнопки.

        Args:
            message: Сообщение с id.
            state: Шаг removing.
            access: Роль.
        """
        if access != AccessDecision.ADMIN:
            await state.clear()
            return
        target = parse_whitelist_target(message.text or "")
        if target.kind == WhitelistTargetKind.INVALID:
            await message.answer("Нужен Telegram ID или @username, 5–32 символа: a-z, 0-9, _")
            return
        if not await self._deny_target(message, target):
            return
        await state.clear()

    async def on_whitelist_action(
        self,
        query: CallbackQuery,
        state: FSMContext,
        access: AccessDecision,
    ) -> None:
        """Кнопки «добавить / удалить / список».

        Args:
            query: Нажатие.
            state: Куда записать следующий шаг.
            access: Роль.
        """
        if access != AccessDecision.ADMIN:
            await query.answer()
            return
        data = query.data or ""
        if data == "whitelist:add":
            await state.set_state(WhitelistStates.adding)
            await query.message.answer(
                "Пришлите Telegram ID числом или @username."  # type: ignore[union-attr]
            )
        elif data == "whitelist:remove":
            await state.set_state(WhitelistStates.removing)
            await query.message.answer(
                "Пришлите Telegram ID или @username, кого убрать."  # type: ignore[union-attr]
            )
        elif data == "whitelist:list":
            await query.message.answer(await self._whitelist_text())  # type: ignore[union-attr]
        await query.answer()

    async def on_unlink_action(self, query: CallbackQuery, state: FSMContext) -> None:
        """Подтверждение отвязки.

        Args:
            query: Нажатие.
            state: Сбрасывается вместе с привязкой.
        """
        if query.data == "unlink:no":
            await query.answer("Оставил как есть")
            return
        user = await self._user_by_id(query.from_user.id)
        manager = self._context.max_manager
        if user is None or manager is None:
            await query.answer()
            return
        await manager.unlink(user.id)
        await state.clear()
        await query.answer("Отвязал")
        if query.message is not None:
            await query.message.answer("MAX отвязан. /link чтобы войти снова.")

    async def fallback(self, message: Message) -> None:
        """Подсказывает команды, когда нет активного шага.

        Args:
            message: Обычное сообщение в личке.
        """
        user = await self._user(message)
        if user is None or user.forum_chat_id is None:
            await message.answer(
                "Команды: /link, /app, /status, /unlink. "
                "Отвечайте в Mini App. Группу с темами вернёт /bind."
            )
            return
        await message.answer(
            "Команды: /link, /new, /status, /unlink. Ответы собеседникам пишутся в темах группы."
        )

    async def _account(self, message: Message):
        """Аккаунт MAX автора сообщения.

        Args:
            message: Сообщение с from_user.

        Returns:
            Строка max_account или None.
        """
        user = await self._user(message)
        if user is None:
            return None
        return await self._context.repository.get_max_account_by_user_id(user.id)

    async def _user(self, message: Message):
        """Строка белого списка.

        Args:
            message: Сообщение.

        Returns:
            Пользователь или None.
        """
        if message.from_user is None:
            return None
        return await self._user_by_id(message.from_user.id)

    async def _user_by_id(self, telegram_id: int):
        """Строка по Telegram ID.

        Args:
            telegram_id: ID.

        Returns:
            Пользователь или None.
        """
        return await self._context.repository.get_user_by_telegram_id(telegram_id)

    async def _status_text(self, message: Message) -> str:
        """Собирает текст /status.

        Args:
            message: Чей статус.

        Returns:
            Несколько строк.
        """
        user = await self._user(message)
        account = None
        if user is not None:
            account = await self._context.repository.get_max_account_by_user_id(user.id)
        if account is None:
            max_line = "MAX: не привязан. /link"
        else:
            max_line = f"MAX: {mask_phone(account.phone)}, {account.status.value.lower()}"
            if account.last_error and account.status == MaxAccountStatus.ERROR:
                max_line += f" ({account.last_error})"
        if user is not None and user.forum_chat_id is not None:
            forum = "Группа-форум: привязана."
        else:
            forum = (
                "Группа-форум: нет. Уведомления приходят в личку, отвечайте в Mini App. "
                "/bind — вернуть темы."
            )
        lines = [max_line, forum]
        if self._context.settings.telegram_web_app_url.strip():
            lines.append("Чаты: /app")
        return "\n".join(lines)

    async def _whitelist_text(self) -> str:
        """Список живых Telegram ID.

        Returns:
            Текст для сообщения.
        """
        users = await self._context.repository.list_active_users()
        if not users:
            return "Белый список пуст."
        lines = ["Белый список:"]
        for user in users:
            mark = "администратор" if user.role == UserRole.ADMIN else "доступ"
            username = f" @{user.username}" if user.username else ""
            lines.append(f"{user.telegram_id}{username} — {mark}")
        return "\n".join(lines)

    async def _allow_target(self, message: Message, target) -> None:
        """Добавляет в белый список по id или username.

        Args:
            message: Куда ответить.
            target: Разобранный аргумент.
        """
        repository = self._context.repository
        if target.kind == WhitelistTargetKind.TELEGRAM_ID:
            assert target.telegram_id is not None
            user = await repository.allow_user(target.telegram_id)
            await message.answer(f"{user.telegram_id} добавлен в белый список.")
            return

        assert target.username_lower is not None
        key = target.username_lower
        known = await repository.get_user_by_username_lower(key)
        if known is not None and known.deleted is None:
            await message.answer(f"@{key} ({known.telegram_id}) уже в белом списке.")
            return
        if known is not None:
            user = await repository.allow_user(known.telegram_id)
            await repository.delete_pending_invite(key)
            await message.answer(f"@{key} ({user.telegram_id}) добавлен в белый список.")
            return

        if message.from_user is None:
            return
        await repository.upsert_pending_invite(key, message.from_user.id)
        await message.answer(f"Когда @{key} нажмёт /start, доступ откроется автоматически.")

    async def _deny_target(self, message: Message, target) -> bool:
        """Убирает доступ по id или username.

        Args:
            message: Куда ответить.
            target: Разобранный аргумент.

        Returns:
            True, если что-то убрали.
        """
        repository = self._context.repository
        if target.kind == WhitelistTargetKind.TELEGRAM_ID:
            assert target.telegram_id is not None
            if not await self._deny(message, target.telegram_id):
                return False
            await message.answer(f"{target.telegram_id} больше не пускает бот.")
            return True

        assert target.username_lower is not None
        key = target.username_lower
        known = await repository.get_user_by_username_lower(key)
        if known is not None and known.deleted is None:
            if not await self._deny(message, known.telegram_id):
                return False
            await message.answer(f"@{key} ({known.telegram_id}) больше не пускает бот.")
            return True
        if await repository.delete_pending_invite(key):
            await message.answer(f"Отложенное приглашение @{key} снято.")
            return True
        await message.answer(f"Нет @{key} в белом списке и нет отложенного приглашения.")
        return False

    async def _deny(self, message: Message, telegram_id: int) -> bool:
        """Убирает id, кроме администратора из настроек.

        Args:
            message: Куда ответить отказом.
            telegram_id: Кого убрать.

        Returns:
            True, если строка выключена.
        """
        if telegram_id == self._context.settings.telegram_admin_id:
            await message.answer("Этот id задан администратором в настройках, его нельзя убрать.")
            return False
        removed = await self._context.repository.deny_user(telegram_id)
        if not removed:
            await message.answer("Такого id в белом списке нет.")
            return False
        return True


class GroupHandlers:
    """Форум-группа: привязка, тишина темы и ответы в MAX."""

    def __init__(self, context: AppContext) -> None:
        """Сохраняет контекст.

        Args:
            context: Репозиторий и мост.
        """
        self._context = context
        self._tag = "GroupHandlers"

    def register(self, router: Router) -> None:
        """Регистрирует команды группы и пересылку обычных сообщений.

        Args:
            router: Роутер супергрупп.
        """
        router.message.register(self.bind_group, Command("bind"))
        router.message.register(self.unbind_group, Command("unbind"))
        router.message.register(self.mute, Command("mute"))
        router.message.register(self.unmute, Command("unmute"))
        for name in _PRIVATE_COMMANDS:
            router.message.register(self.private_only, Command(name))
        router.message.register(self.relay)
        router.edited_message.register(self.relay_edit)
        router.my_chat_member.register(self.on_bot_added)

    async def bind_group(self, message: Message) -> None:
        """Закрепляет эту супергруппу за отправителем.

        Args:
            message: Команда /bind.
        """
        if not message.chat.is_forum:
            await message.answer("Включите темы в настройках группы и напишите /bind ещё раз.")
            return
        user = await self._sender(message)
        if user is None:
            return
        result = await self._context.repository.bind_forum(user.id, message.chat.id)
        if result == "taken":
            await message.answer("Эта группа уже закреплена за другим человеком.")
            return
        if result == "same":
            await message.answer("Эта группа уже привязана к вам.")
            await self._sync_after_bind(user)
            return
        await message.answer(
            "Группа привязана. Каждый чат MAX получит свою тему. "
            "Ответ внутри темы уходит обратно в MAX."
        )
        await self._sync_after_bind(user)

    async def unbind_group(self, message: Message) -> None:
        """Отвязывает группу, если она принадлежит отправителю.

        Args:
            message: Команда /unbind.
        """
        user = await self._sender(message)
        if user is None or user.forum_chat_id != message.chat.id:
            return
        await self._context.repository.clear_forum(user.id)
        await message.answer(
            "Группа отвязана. Буду присылать уведомления в личку, отвечайте в Mini App. "
            "/bind — вернуть темы."
        )

    async def mute(self, message: Message) -> None:
        """Выключает звук темы. Сообщения продолжают приходить.

        Args:
            message: Команда /mute внутри темы.
        """
        await self._set_mute(
            message,
            True,
            "Уведомления этой темы выключены. Сообщения всё равно приходят.",
        )

    async def unmute(self, message: Message) -> None:
        """Включает звук темы.

        Args:
            message: Команда /unmute.
        """
        await self._set_mute(message, False, "Уведомления этой темы включены.")

    async def relay(self, message: Message) -> None:
        """Отправляет сообщение из темы в MAX.

        Args:
            message: Обычное сообщение в супергруппе.
        """
        if _is_service(message) or message.from_user is None:
            return
        thread_id = message.message_thread_id
        if thread_id in (None, GENERAL_TOPIC_ID):
            await message.answer(
                "Напишите внутри темы чата — так ответ попадёт в нужный диалог MAX."
            )
            return
        prepared = await self._prepare_topic(message, thread_id)
        if prepared is None:
            return
        run, account_id, max_chat_id = prepared
        async with run.lock:
            bridge = self._context.bridge
            if bridge is None:
                return
            await bridge.forward_telegram_message(run.client, account_id, max_chat_id, message)

    async def relay_edit(self, message: Message) -> None:
        """Переносит правку своего исходящего сообщения в MAX.

        Args:
            message: Отредактированное сообщение.
        """
        thread_id = message.message_thread_id
        if thread_id in (None, GENERAL_TOPIC_ID):
            return
        prepared = await self._prepare_topic(message, thread_id)
        if prepared is None:
            return
        run, account_id, _max_chat_id = prepared
        async with run.lock:
            bridge = self._context.bridge
            if bridge is None:
                return
            await bridge.forward_telegram_edit(run.client, account_id, message)

    async def on_bot_added(self, event: ChatMemberUpdated) -> None:
        """Если бота сделали администратором, а группы у человека ещё нет — привязывает её.

        Args:
            event: Смена прав бота.
        """
        if not event.chat.is_forum:
            return
        if event.new_chat_member.status != ChatMemberStatus.ADMINISTRATOR:
            return
        if event.from_user is None:
            return
        user = await self._context.repository.get_user_by_telegram_id(event.from_user.id)
        if user is None or user.deleted is not None or user.forum_chat_id is not None:
            return
        result = await self._context.repository.bind_forum(user.id, event.chat.id)
        if result != "ok":
            return
        await event.bot.send_message(
            event.chat.id,
            "Группа привязана. Чаты MAX появятся отдельными темами.",
        )
        await self._sync_after_bind(user)

    async def private_only(self, message: Message) -> None:
        """Команды лички, написанные в группе, не уходят в MAX.

        Args:
            message: Команда в супергруппе.
        """
        username = None
        if message.bot is not None:
            me = await message.bot.get_me()
            username = me.username
        await message.answer(private_command_reply(username))

    async def _sync_after_bind(self, user) -> None:
        """После привязки группы переносит историю в темы, которых ещё не было.

        Args:
            user: Владелец группы.
        """
        account = await self._context.repository.get_max_account_by_user_id(user.id)
        if account is None or account.status != MaxAccountStatus.ACTIVE:
            return
        manager = self._context.max_manager
        if manager is None:
            return
        await manager.sync_account(account.id)

    async def _set_mute(self, message: Message, muted: bool, confirmation: str) -> None:
        """Меняет флаг звука у темы.

        Args:
            message: Команда в теме.
            muted: Новое значение.
            confirmation: Что ответить.
        """
        thread_id = message.message_thread_id
        if thread_id in (None, GENERAL_TOPIC_ID):
            await message.answer("Эту команду нужно писать внутри темы чата.")
            return
        owner = await self._owner(message)
        if owner is None:
            return
        account = await self._context.repository.get_max_account_by_user_id(owner.id)
        bridge = self._context.bridge
        if account is None or bridge is None:
            await message.answer("Сначала привяжите MAX в личке бота: /link")
            return
        changed = await bridge.set_muted(account.id, thread_id, muted)
        if not changed:
            await message.answer("Эта тема не связана с чатом MAX.")
            return
        await message.answer(confirmation)

    async def _prepare_topic(self, message: Message, thread_id: int):
        """Проверяет, что писать в MAX из этой темы можно.

        Args:
            message: Сообщение.
            thread_id: Тема.

        Returns:
            Прогон клиента, id аккаунта и id чата MAX. None, если отправлять некуда.
        """
        owner = await self._owner(message)
        if owner is None:
            return None
        if message.from_user is None or message.from_user.id != owner.telegram_id:
            return None
        account = await self._context.repository.get_max_account_by_user_id(owner.id)
        if account is None or account.status != MaxAccountStatus.ACTIVE:
            await message.answer("MAX не подключён. Напишите боту в личку /link.")
            return None
        chat = await self._context.repository.get_chat_by_topic(account.id, thread_id)
        if chat is None:
            await message.answer("Эта тема не связана с чатом MAX.")
            return None
        manager = self._context.max_manager
        if manager is None:
            return None
        finder = getattr(manager, "account_run_for_send", None)
        run = finder(account.id) if finder is not None else manager.run_for(account.id)
        if run is None:
            await message.answer(
                "Клиент MAX ещё поднимается или сессия оборвалась. /status в личке."
            )
            return None
        return run, account.id, chat.max_chat_id

    async def _owner(self, message: Message):
        """Владелец этой группы.

        Args:
            message: Сообщение в группе.

        Returns:
            Пользователь или None, если группа чужая или не привязана.
        """
        return await self._context.repository.find_user_by_forum(message.chat.id)

    async def _sender(self, message: Message):
        """Автор команды.

        Args:
            message: Сообщение.

        Returns:
            Строка пользователя.
        """
        if message.from_user is None:
            return None
        return await self._context.repository.get_user_by_telegram_id(message.from_user.id)


def _is_service(message: Message) -> bool:
    """Служебные сообщения форума не надо слать в MAX.

    Args:
        message: Сообщение группы.

    Returns:
        True, если это не реплика человека.
    """
    return bool(
        message.forum_topic_created
        or message.forum_topic_edited
        or message.forum_topic_closed
        or message.forum_topic_reopened
        or message.new_chat_members
        or message.left_chat_member
        or message.pinned_message
        or message.group_chat_created
    )
