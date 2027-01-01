"""Запросы к таблицам моста. Одна операция — одна короткая сессия."""

from datetime import UTC, datetime

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import (
    MaxAccount,
    MaxAccountStatus,
    MaxChat,
    MessageDirection,
    MessageLink,
    PendingInvite,
    StoredMessage,
    TelegramUser,
    UserRole,
)
from app.telegram_username import storage_username
from app.webapp.search import (
    SEARCH_ACCOUNT_CAP,
    SEARCH_MAX_AGE_MS,
    fold_search,
    like_needle,
)


class PhoneAlreadyLinkedError(Exception):
    """Этот номер MAX уже привязан к другому Telegram."""


class Repository:
    """Чтение и запись служебных данных."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        """Сохраняет фабрику сессий.

        Args:
            sessions: Фабрика из database.create_session_factory.
        """
        self._sessions = sessions

    async def is_active_member(self, telegram_id: int) -> bool:
        """Проверяет, есть ли живая строка белого списка.

        Args:
            telegram_id: Telegram ID.

        Returns:
            True, если человек не удалён.
        """
        user = await self.get_user_by_telegram_id(telegram_id)
        return user is not None and user.deleted is None

    async def get_user_by_telegram_id(self, telegram_id: int) -> TelegramUser | None:
        """Ищет пользователя по Telegram ID.

        Args:
            telegram_id: Telegram ID.

        Returns:
            Строка или None.
        """
        async with self._sessions() as session:
            result = await session.execute(
                select(TelegramUser).where(TelegramUser.telegram_id == telegram_id)
            )
            return _detach(session, result.scalar_one_or_none())

    async def get_user_by_id(self, user_id: int) -> TelegramUser | None:
        """Ищет пользователя по внутреннему id.

        Args:
            user_id: telegram_user.id.

        Returns:
            Строка или None.
        """
        async with self._sessions() as session:
            return _detach(session, await session.get(TelegramUser, user_id))

    async def find_user_by_forum(self, forum_chat_id: int) -> TelegramUser | None:
        """Чья это форум-группа.

        Args:
            forum_chat_id: id супергруппы.

        Returns:
            Владелец или None.
        """
        async with self._sessions() as session:
            result = await session.execute(
                select(TelegramUser).where(TelegramUser.forum_chat_id == forum_chat_id)
            )
            return _detach(session, result.scalar_one_or_none())

    async def save_profile(
        self,
        telegram_id: int,
        username: str | None,
        first_name: str | None,
        last_name: str | None,
        *,
        as_admin: bool,
    ) -> TelegramUser:
        """Обновляет имя. Администратора создаёт, если строки ещё нет.

        Args:
            telegram_id: Telegram ID.
            username: @username без собаки, как отдаёт Telegram.
            first_name: Имя.
            last_name: Фамилия.
            as_admin: Принудительно роль ADMIN и снятие deleted.

        Returns:
            Актуальная строка.
        """
        now = datetime.now(UTC)
        stored_username, username_lower = storage_username(username)
        display_name = _display_name(first_name, last_name, stored_username)
        async with self._sessions() as session:
            result = await session.execute(
                select(TelegramUser).where(TelegramUser.telegram_id == telegram_id)
            )
            user = result.scalar_one_or_none()
            if user is None:
                user = TelegramUser(
                    telegram_id=telegram_id,
                    username=stored_username,
                    username_lower=username_lower,
                    first_name=first_name,
                    last_name=last_name,
                    display_name=display_name,
                    role=UserRole.ADMIN if as_admin else UserRole.USER,
                    last_seen_at=now,
                )
                session.add(user)
            else:
                user.username = stored_username
                user.username_lower = username_lower
                user.first_name = first_name
                user.last_name = last_name
                user.display_name = display_name
                user.last_seen_at = now
                user.updated = now
                if as_admin:
                    user.role = UserRole.ADMIN
                    user.deleted = None
            await session.commit()
            return _detach(session, user)

    async def ensure_admin(self, telegram_id: int) -> None:
        """Гарантирует строку администратора, не затирая его имя.

        Args:
            telegram_id: TELEGRAM_ADMIN_ID.
        """
        now = datetime.now(UTC)
        async with self._sessions() as session:
            result = await session.execute(
                select(TelegramUser).where(TelegramUser.telegram_id == telegram_id)
            )
            user = result.scalar_one_or_none()
            if user is None:
                session.add(TelegramUser(telegram_id=telegram_id, role=UserRole.ADMIN))
            else:
                user.role = UserRole.ADMIN
                user.deleted = None
                user.updated = now
            await session.commit()

    async def get_user_by_username_lower(self, username_lower: str) -> TelegramUser | None:
        """Ищет строку по username без учёта регистра.

        Args:
            username_lower: Уже нормализованный username.

        Returns:
            Последняя строка с таким username или None.
        """
        async with self._sessions() as session:
            result = await session.execute(
                select(TelegramUser)
                .where(TelegramUser.username_lower == username_lower)
                .order_by(TelegramUser.id.desc())
                .limit(1)
            )
            return _detach(session, result.scalar_one_or_none())

    async def get_active_user_by_username_lower(self, username_lower: str) -> TelegramUser | None:
        """Живая строка белого списка с таким username.

        Args:
            username_lower: Нормализованный username.

        Returns:
            Пользователь без deleted или None.
        """
        user = await self.get_user_by_username_lower(username_lower)
        if user is None or user.deleted is not None:
            return None
        return user

    async def upsert_pending_invite(
        self,
        username_lower: str,
        invited_by_telegram_id: int,
    ) -> PendingInvite:
        """Создаёт или обновляет отложенное приглашение.

        Args:
            username_lower: Кого ждём.
            invited_by_telegram_id: Кто пригласил.

        Returns:
            Строка pending_invite.
        """
        now = datetime.now(UTC)
        async with self._sessions() as session:
            result = await session.execute(
                select(PendingInvite).where(PendingInvite.username_lower == username_lower)
            )
            invite = result.scalar_one_or_none()
            if invite is None:
                invite = PendingInvite(
                    username_lower=username_lower,
                    invited_by_telegram_id=invited_by_telegram_id,
                )
                session.add(invite)
            else:
                invite.invited_by_telegram_id = invited_by_telegram_id
                invite.created = now
            await session.commit()
            return _detach(session, invite)

    async def get_pending_invite(self, username_lower: str) -> PendingInvite | None:
        """Читает отложенное приглашение.

        Args:
            username_lower: Ключ.

        Returns:
            Строка или None.
        """
        async with self._sessions() as session:
            result = await session.execute(
                select(PendingInvite).where(PendingInvite.username_lower == username_lower)
            )
            return _detach(session, result.scalar_one_or_none())

    async def take_pending_invite(self, username_lower: str) -> PendingInvite | None:
        """Забирает приглашение, чтобы его нельзя было применить дважды.

        Args:
            username_lower: Ключ.

        Returns:
            Удалённая строка или None.
        """
        async with self._sessions() as session:
            result = await session.execute(
                select(PendingInvite).where(PendingInvite.username_lower == username_lower)
            )
            invite = result.scalar_one_or_none()
            if invite is None:
                return None
            await session.delete(invite)
            await session.commit()
            return _detach(session, invite)

    async def delete_pending_invite(self, username_lower: str) -> bool:
        """Удаляет ожидание по username.

        Args:
            username_lower: Ключ.

        Returns:
            True, если строка была.
        """
        async with self._sessions() as session:
            result = await session.execute(
                select(PendingInvite).where(PendingInvite.username_lower == username_lower)
            )
            invite = result.scalar_one_or_none()
            if invite is None:
                return False
            await session.delete(invite)
            await session.commit()
            return True

    async def allow_user(self, telegram_id: int) -> TelegramUser:
        """Добавляет Telegram ID в белый список или возвращает ранее удалённого.

        Args:
            telegram_id: Кого пустить.

        Returns:
            Строка пользователя.
        """
        now = datetime.now(UTC)
        async with self._sessions() as session:
            result = await session.execute(
                select(TelegramUser).where(TelegramUser.telegram_id == telegram_id)
            )
            user = result.scalar_one_or_none()
            if user is None:
                user = TelegramUser(telegram_id=telegram_id, role=UserRole.USER)
                session.add(user)
            else:
                user.deleted = None
                if user.role != UserRole.ADMIN:
                    user.role = UserRole.USER
                user.updated = now
            await session.commit()
            return _detach(session, user)

    async def deny_user(self, telegram_id: int) -> bool:
        """Мягко выключает доступ.

        Args:
            telegram_id: Кого убрать.

        Returns:
            True, если строка была.
        """
        now = datetime.now(UTC)
        async with self._sessions() as session:
            result = await session.execute(
                select(TelegramUser).where(TelegramUser.telegram_id == telegram_id)
            )
            user = result.scalar_one_or_none()
            if user is None or user.deleted is not None:
                return False
            user.deleted = now
            user.updated = now
            await session.commit()
            return True

    async def list_active_users(self) -> list[TelegramUser]:
        """Живые строки белого списка, администратор первым по роли не сортируется.

        Returns:
            Пользователи без deleted, по Telegram ID.
        """
        async with self._sessions() as session:
            result = await session.execute(
                select(TelegramUser)
                .where(TelegramUser.deleted.is_(None))
                .order_by(TelegramUser.telegram_id)
            )
            users = list(result.scalars().all())
            for user in users:
                session.expunge(user)
            return users

    async def bind_forum(self, user_id: int, forum_chat_id: int) -> str:
        """Закрепляет форум-группу за пользователем.

        Args:
            user_id: telegram_user.id.
            forum_chat_id: id супергруппы.

        Returns:
            ok, same или taken.
        """
        now = datetime.now(UTC)
        async with self._sessions() as session:
            owner_result = await session.execute(
                select(TelegramUser).where(TelegramUser.forum_chat_id == forum_chat_id)
            )
            owner = owner_result.scalar_one_or_none()
            if owner is not None and owner.id != user_id:
                return "taken"
            user = await session.get(TelegramUser, user_id)
            if user is None:
                return "missing"
            if user.forum_chat_id == forum_chat_id:
                return "same"
            user.forum_chat_id = forum_chat_id
            user.updated = now
            await session.commit()
            return "ok"

    async def clear_forum(self, user_id: int) -> None:
        """Отвязывает форум-группу.

        Args:
            user_id: telegram_user.id.
        """
        async with self._sessions() as session:
            user = await session.get(TelegramUser, user_id)
            if user is None:
                return
            user.forum_chat_id = None
            user.updated = datetime.now(UTC)
            await session.commit()

    async def get_max_account_by_user_id(self, user_id: int) -> MaxAccount | None:
        """Аккаунт MAX этого человека.

        Args:
            user_id: telegram_user.id.

        Returns:
            Строка или None.
        """
        async with self._sessions() as session:
            result = await session.execute(select(MaxAccount).where(MaxAccount.user_id == user_id))
            return _detach(session, result.scalar_one_or_none())

    async def get_max_account(self, account_id: int) -> MaxAccount | None:
        """Аккаунт MAX по id.

        Args:
            account_id: max_account.id.

        Returns:
            Строка или None.
        """
        async with self._sessions() as session:
            return _detach(session, await session.get(MaxAccount, account_id))

    async def list_accounts_to_restore(self) -> list[MaxAccount]:
        """Активные аккаунты, у которых есть зашифрованная сессия.

        Returns:
            Список аккаунтов для подъёма после рестарта.
        """
        async with self._sessions() as session:
            result = await session.execute(
                select(MaxAccount).where(
                    MaxAccount.status == MaxAccountStatus.ACTIVE,
                    MaxAccount.session_ciphertext.is_not(None),
                )
            )
            rows = list(result.scalars().all())
            for row in rows:
                session.expunge(row)
            return rows

    async def delete_pending_accounts(self) -> int:
        """Удаляет оборванные привязки после рестарта.

        Returns:
            Сколько строк удалено.
        """
        async with self._sessions() as session:
            result = await session.execute(
                select(MaxAccount).where(MaxAccount.status == MaxAccountStatus.PENDING)
            )
            rows = list(result.scalars().all())
            for row in rows:
                await session.delete(row)
            await session.commit()
            return len(rows)

    async def create_max_account(self, user_id: int, phone: str) -> MaxAccount:
        """Создаёт привязку в статусе PENDING.

        Args:
            user_id: telegram_user.id.
            phone: Нормализованный номер.

        Returns:
            Новая строка.

        Raises:
            PhoneAlreadyLinkedError: Номер занят другим пользователем.
        """
        async with self._sessions() as session:
            account = MaxAccount(
                user_id=user_id,
                phone=phone,
                status=MaxAccountStatus.PENDING,
            )
            session.add(account)
            try:
                await session.commit()
            except IntegrityError as error:
                await session.rollback()
                raise PhoneAlreadyLinkedError(phone) from error
            return _detach(session, account)

    async def activate_max_account(
        self,
        account_id: int,
        max_user_id: int | None,
        display_name: str | None,
    ) -> None:
        """Помечает аккаунт вошедшим.

        Args:
            account_id: max_account.id.
            max_user_id: id профиля MAX.
            display_name: Имя профиля.
        """
        async with self._sessions() as session:
            account = await session.get(MaxAccount, account_id)
            if account is None:
                return
            account.status = MaxAccountStatus.ACTIVE
            account.max_user_id = max_user_id
            account.display_name = display_name
            account.last_error = None
            account.updated = datetime.now(UTC)
            await session.commit()

    async def mark_max_account_error(self, account_id: int, reason: str) -> None:
        """Запоминает, что сессия не поднялась. Шифротекст не трогает.

        Args:
            account_id: max_account.id.
            reason: Короткая причина для /status, без токенов.
        """
        async with self._sessions() as session:
            account = await session.get(MaxAccount, account_id)
            if account is None:
                return
            account.status = MaxAccountStatus.ERROR
            account.last_error = reason[:500]
            account.updated = datetime.now(UTC)
            await session.commit()

    async def list_account_chats(self, account_id: int) -> list[MaxChat]:
        """Чаты аккаунта, пока строки ещё не стёрты каскадом.

        Args:
            account_id: max_account.id.

        Returns:
            Строки max_chat, в том числе с id тем форума.
        """
        async with self._sessions() as session:
            result = await session.execute(
                select(MaxChat).where(MaxChat.max_account_id == account_id)
            )
            chats: list[MaxChat] = []
            for chat in result.scalars():
                detached = _detach(session, chat)
                if detached is not None:
                    chats.append(detached)
            return chats

    async def delete_max_account(self, account_id: int) -> None:
        """Удаляет аккаунт вместе с чатами и соответствием id.

        Args:
            account_id: max_account.id.
        """
        async with self._sessions() as session:
            account = await session.get(MaxAccount, account_id)
            if account is None:
                return
            await session.delete(account)
            await session.commit()

    async def read_session_ciphertext(self, account_id: int) -> bytes | None:
        """Читает шифротекст сессии.

        Args:
            account_id: max_account.id.

        Returns:
            Байты или None.
        """
        async with self._sessions() as session:
            account = await session.get(MaxAccount, account_id)
            if account is None:
                return None
            return account.session_ciphertext

    async def write_session_ciphertext(self, account_id: int, payload: bytes | None) -> None:
        """Записывает шифротекст сессии.

        Args:
            account_id: max_account.id.
            payload: Токен Fernet или None, чтобы забыть сессию.
        """
        async with self._sessions() as session:
            account = await session.get(MaxAccount, account_id)
            if account is None:
                return
            account.session_ciphertext = payload
            account.updated = datetime.now(UTC)
            await session.commit()

    async def get_or_create_chat(
        self,
        account_id: int,
        max_chat_id: int,
        title: str | None,
        chat_type: str | None,
    ) -> MaxChat:
        """Находит чат или заводит строку без темы. Тему создаём при первом сообщении.

        Args:
            account_id: max_account.id.
            max_chat_id: id чата MAX.
            title: Текущее название.
            chat_type: DIALOG, CHAT или CHANNEL.

        Returns:
            Строка чата.
        """
        now = datetime.now(UTC)
        async with self._sessions() as session:
            result = await session.execute(
                select(MaxChat).where(
                    MaxChat.max_account_id == account_id,
                    MaxChat.max_chat_id == max_chat_id,
                )
            )
            chat = result.scalar_one_or_none()
            if chat is None:
                chat = MaxChat(
                    max_account_id=account_id,
                    max_chat_id=max_chat_id,
                    title=title,
                    chat_type=chat_type,
                )
                session.add(chat)
            else:
                if title:
                    chat.title = title
                if chat_type:
                    chat.chat_type = chat_type
                chat.updated = now
            await session.commit()
            return _detach(session, chat)

    async def get_chat_by_topic(self, account_id: int, topic_id: int) -> MaxChat | None:
        """Чат MAX по номеру темы.

        Args:
            account_id: max_account.id.
            topic_id: message_thread_id.

        Returns:
            Строка или None.
        """
        async with self._sessions() as session:
            result = await session.execute(
                select(MaxChat).where(
                    MaxChat.max_account_id == account_id,
                    MaxChat.telegram_topic_id == topic_id,
                )
            )
            return _detach(session, result.scalar_one_or_none())

    async def set_topic(self, chat_row_id: int, topic_id: int) -> None:
        """Запоминает тему форума.

        Args:
            chat_row_id: max_chat.id.
            topic_id: message_thread_id.
        """
        async with self._sessions() as session:
            chat = await session.get(MaxChat, chat_row_id)
            if chat is None:
                return
            chat.telegram_topic_id = topic_id
            chat.updated = datetime.now(UTC)
            await session.commit()

    async def clear_topic(self, chat_row_id: int) -> None:
        """Сбрасывает тему, которой в группе уже нет.

        Args:
            chat_row_id: max_chat.id.
        """
        async with self._sessions() as session:
            chat = await session.get(MaxChat, chat_row_id)
            if chat is None:
                return
            chat.telegram_topic_id = None
            chat.updated = datetime.now(UTC)
            await session.commit()

    async def clear_message_links(self, chat_row_id: int) -> None:
        """Забывает пары id этого чата, чтобы новая тема получила сообщения снова.

        Пока тема та же, пары остаются и не дают отправить то же сообщение второй раз.

        Args:
            chat_row_id: max_chat.id.
        """
        async with self._sessions() as session:
            await session.execute(delete(MessageLink).where(MessageLink.max_chat_id == chat_row_id))
            await session.commit()

    async def set_muted(self, chat_row_id: int, muted: bool) -> None:
        """Включает или выключает звук темы.

        Args:
            chat_row_id: max_chat.id.
            muted: True — без звука.
        """
        async with self._sessions() as session:
            chat = await session.get(MaxChat, chat_row_id)
            if chat is None:
                return
            chat.notifications_muted = muted
            chat.updated = datetime.now(UTC)
            await session.commit()

    async def mark_seen(self, chat_row_id: int, message_id: int) -> None:
        """Двигает курсор синхронизации вперёд.

        Args:
            chat_row_id: max_chat.id.
            message_id: id сообщения MAX.
        """
        async with self._sessions() as session:
            chat = await session.get(MaxChat, chat_row_id)
            if chat is None:
                return
            if chat.last_sync_message_id is None or message_id > chat.last_sync_message_id:
                chat.last_sync_message_id = message_id
                chat.updated = datetime.now(UTC)
                await session.commit()

    async def has_message_link(self, chat_row_id: int, max_message_id: int) -> bool:
        """Уже пересылали это сообщение MAX.

        Args:
            chat_row_id: max_chat.id.
            max_message_id: id в MAX.

        Returns:
            True, если есть хотя бы одна пара.
        """
        async with self._sessions() as session:
            result = await session.execute(
                select(MessageLink.id)
                .where(
                    MessageLink.max_chat_id == chat_row_id,
                    MessageLink.max_message_id == max_message_id,
                )
                .limit(1)
            )
            return result.scalar_one_or_none() is not None

    async def has_message_link_in_telegram(
        self,
        chat_row_id: int,
        max_message_id: int,
        telegram_chat_id: int,
    ) -> bool:
        """Уже уходило ли это сообщение MAX именно в этот чат Telegram.

        Ссылка в личку не считается доставкой в форум: после /bind история
        переносится в тему.

        Args:
            chat_row_id: max_chat.id.
            max_message_id: id в MAX.
            telegram_chat_id: Форум или личка.

        Returns:
            True, если пара уже есть.
        """
        async with self._sessions() as session:
            result = await session.execute(
                select(MessageLink.id)
                .where(
                    MessageLink.max_chat_id == chat_row_id,
                    MessageLink.max_message_id == max_message_id,
                    MessageLink.telegram_chat_id == telegram_chat_id,
                )
                .limit(1)
            )
            return result.scalar_one_or_none() is not None

    async def max_linked_message_id(
        self,
        chat_row_id: int,
        telegram_chat_id: int,
    ) -> int | None:
        """Самый большой id MAX, который уже ушёл в этот чат Telegram.

        Args:
            chat_row_id: max_chat.id.
            telegram_chat_id: Форум или личка.

        Returns:
            id или None, если в этот чат ещё ничего не копировали.
        """
        async with self._sessions() as session:
            result = await session.execute(
                select(func.max(MessageLink.max_message_id)).where(
                    MessageLink.max_chat_id == chat_row_id,
                    MessageLink.telegram_chat_id == telegram_chat_id,
                )
            )
            value = result.scalar_one_or_none()
            return int(value) if value is not None else None

    async def add_message_links(
        self,
        chat_row_id: int,
        max_message_id: int,
        telegram_chat_id: int,
        telegram_message_ids: list[int],
        direction: MessageDirection,
    ) -> None:
        """Запоминает id сообщений Telegram для одного сообщения MAX.

        Args:
            chat_row_id: max_chat.id.
            max_message_id: id в MAX.
            telegram_chat_id: Куда отправили: форум или личка.
            telegram_message_ids: id сообщений Telegram.
            direction: INCOMING или OUTGOING.
        """
        if not telegram_message_ids:
            return
        async with self._sessions() as session:
            for telegram_message_id in telegram_message_ids:
                session.add(
                    MessageLink(
                        max_chat_id=chat_row_id,
                        max_message_id=max_message_id,
                        telegram_chat_id=telegram_chat_id,
                        telegram_message_id=telegram_message_id,
                        direction=direction,
                    )
                )
            await session.commit()

    async def list_telegram_message_ids(self, chat_row_id: int, max_message_id: int) -> list[int]:
        """Все Telegram id, которыми представлено сообщение MAX.

        Args:
            chat_row_id: max_chat.id.
            max_message_id: id в MAX.

        Returns:
            id по возрастанию.
        """
        links = await self.list_links_for_max_message(chat_row_id, max_message_id)
        return [link.telegram_message_id for link in links]

    async def find_telegram_message_id(
        self,
        chat_row_id: int,
        max_message_id: int,
        telegram_chat_id: int,
    ) -> int | None:
        """Первое сообщение Telegram в этом чате для сообщения MAX.

        Пара ищется по индексу (max_chat_id, max_message_id). Обратный путь,
        Telegram → MAX, закрывает уникальный ключ (telegram_chat_id, telegram_message_id).
        Отдельная миграция не нужна: оба направления уже есть в схеме.
        Личка и форум одного сообщения не смешиваются: берётся только этот чат.

        Args:
            chat_row_id: max_chat.id.
            max_message_id: id в MAX.
            telegram_chat_id: Форум или личка, куда отвечаем.

        Returns:
            Самый ранний telegram message id или None.
        """
        async with self._sessions() as session:
            result = await session.execute(
                select(MessageLink.telegram_message_id)
                .where(
                    MessageLink.max_chat_id == chat_row_id,
                    MessageLink.max_message_id == max_message_id,
                    MessageLink.telegram_chat_id == telegram_chat_id,
                )
                .order_by(MessageLink.telegram_message_id)
                .limit(1)
            )
            value = result.scalar_one_or_none()
            return int(value) if value is not None else None

    async def list_links_for_max_message(
        self,
        chat_row_id: int,
        max_message_id: int,
    ) -> list[MessageLink]:
        """Пары id для правки и удаления.

        Args:
            chat_row_id: max_chat.id.
            max_message_id: id в MAX.

        Returns:
            Строки message_link.
        """
        async with self._sessions() as session:
            result = await session.execute(
                select(MessageLink)
                .where(
                    MessageLink.max_chat_id == chat_row_id,
                    MessageLink.max_message_id == max_message_id,
                )
                .order_by(MessageLink.telegram_message_id)
            )
            rows = list(result.scalars().all())
            for row in rows:
                session.expunge(row)
            return rows

    async def find_link_by_telegram(
        self,
        telegram_chat_id: int,
        telegram_message_id: int,
    ) -> MessageLink | None:
        """Ищет пару по сообщению Telegram. Так ответ в теме находит сообщение MAX.

        Args:
            telegram_chat_id: id чата Telegram.
            telegram_message_id: id сообщения.

        Returns:
            Строка или None.
        """
        async with self._sessions() as session:
            result = await session.execute(
                select(MessageLink).where(
                    MessageLink.telegram_chat_id == telegram_chat_id,
                    MessageLink.telegram_message_id == telegram_message_id,
                )
            )
            return _detach(session, result.scalar_one_or_none())

    async def remember_search_messages(self, account_id: int, rows: list[dict]) -> None:
        """Кладёт или обновляет текст сообщений одного аккаунта.

        Args:
            account_id: max_account.id. Чужой аккаунт сюда не передаётся.
            rows: chat_id, message_id, sent_ms, text.
        """
        payload = []
        for row in rows:
            text = str(row.get("text") or "").strip()
            if not text:
                continue
            payload.append(
                {
                    "max_account_id": account_id,
                    "max_chat_id": int(row["chat_id"]),
                    "max_message_id": int(row["message_id"]),
                    "sent_ms": int(row.get("sent_ms") or 0),
                    "text": text,
                    "search_text": fold_search(text),
                }
            )
        if not payload:
            return
        async with self._sessions() as session:
            statement = pg_insert(StoredMessage).values(payload)
            statement = statement.on_conflict_do_update(
                constraint="stored_message__account_chat_message_uidx",
                set_={
                    "sent_ms": statement.excluded.sent_ms,
                    "text": statement.excluded.text,
                    "search_text": statement.excluded.search_text,
                },
            )
            await session.execute(statement)
            await session.commit()
        await self.trim_search_messages(account_id)

    async def trim_search_messages(
        self,
        account_id: int,
        *,
        now_ms: int | None = None,
        cap: int = SEARCH_ACCOUNT_CAP,
        max_age_ms: int = SEARCH_MAX_AGE_MS,
    ) -> None:
        """Убирает старые и лишние строки индекса одного аккаунта.

        Потолок — 20 000 сообщений, срок — год от времени сообщения.

        Args:
            account_id: max_account.id.
            now_ms: Текущее время или None, чтобы взять часы процесса.
            cap: Сколько строк оставить.
            max_age_ms: Возраст, после которого строка удаляется.
        """
        moment = int(datetime.now(UTC).timestamp() * 1000) if now_ms is None else now_ms
        cutoff = moment - max_age_ms
        async with self._sessions() as session:
            await session.execute(
                delete(StoredMessage).where(
                    StoredMessage.max_account_id == account_id,
                    StoredMessage.sent_ms > 0,
                    StoredMessage.sent_ms < cutoff,
                )
            )
            total = await session.scalar(
                select(func.count())
                .select_from(StoredMessage)
                .where(StoredMessage.max_account_id == account_id)
            )
            extra = int(total or 0) - cap
            if extra > 0:
                oldest = (
                    select(StoredMessage.id)
                    .where(StoredMessage.max_account_id == account_id)
                    .order_by(StoredMessage.sent_ms.asc(), StoredMessage.max_message_id.asc())
                    .limit(extra)
                )
                await session.execute(delete(StoredMessage).where(StoredMessage.id.in_(oldest)))
            await session.commit()

    async def forget_search_messages(
        self,
        account_id: int,
        chat_id: int,
        message_ids: list[int],
    ) -> None:
        """Убирает удалённые сообщения из индекса этого аккаунта.

        Args:
            account_id: max_account.id.
            chat_id: Чат MAX.
            message_ids: Какие сообщения удалили.
        """
        if not message_ids:
            return
        async with self._sessions() as session:
            await session.execute(
                delete(StoredMessage).where(
                    StoredMessage.max_account_id == account_id,
                    StoredMessage.max_chat_id == chat_id,
                    StoredMessage.max_message_id.in_(message_ids),
                )
            )
            await session.commit()

    async def search_stored_messages(
        self,
        account_id: int,
        query: str,
        *,
        chat_id: int | None,
        before_ms: int | None,
        before_id: int | None,
        limit: int,
    ) -> tuple[list[StoredMessage], int]:
        """Ищет текст только внутри одного аккаунта, от новых к старым.

        Args:
            account_id: max_account.id владельца запроса.
            query: Строка пользователя.
            chat_id: Чат или None для поиска по всем чатам аккаунта.
            before_ms: Курсор времени предыдущей страницы.
            before_id: Курсор id при том же времени.
            limit: Сколько строк вернуть.

        Returns:
            Страница и общее число совпадений.
        """
        needle = like_needle(query)
        filters = [
            StoredMessage.max_account_id == account_id,
            StoredMessage.search_text.like(needle, escape="\\"),
        ]
        if chat_id is not None:
            filters.append(StoredMessage.max_chat_id == chat_id)
        async with self._sessions() as session:
            total = await session.scalar(
                select(func.count()).select_from(StoredMessage).where(*filters)
            )
            page_filters = list(filters)
            if before_ms is not None and before_id is not None:
                page_filters.append(
                    or_(
                        StoredMessage.sent_ms < before_ms,
                        and_(
                            StoredMessage.sent_ms == before_ms,
                            StoredMessage.max_message_id < before_id,
                        ),
                    )
                )
            result = await session.execute(
                select(StoredMessage)
                .where(*page_filters)
                .order_by(StoredMessage.sent_ms.desc(), StoredMessage.max_message_id.desc())
                .limit(limit)
            )
            rows = list(result.scalars().all())
            for row in rows:
                session.expunge(row)
            return rows, int(total or 0)

    async def chat_titles_for_account(
        self,
        account_id: int,
        chat_ids: list[int],
    ) -> dict[int, str]:
        """Имена чатов этого аккаунта для строк поиска.

        Args:
            account_id: max_account.id.
            chat_ids: Чаты MAX.

        Returns:
            id чата MAX → название, если оно уже записано.
        """
        if not chat_ids:
            return {}
        async with self._sessions() as session:
            result = await session.execute(
                select(MaxChat).where(
                    MaxChat.max_account_id == account_id,
                    MaxChat.max_chat_id.in_(chat_ids),
                )
            )
            titles: dict[int, str] = {}
            for row in result.scalars().all():
                if row.title:
                    titles[int(row.max_chat_id)] = row.title
            return titles


def _detach[T](session: AsyncSession, instance: T | None) -> T | None:
    """Отцепляет объект от сессии, чтобы его поля жили после закрытия.

    Args:
        session: Текущая сессия.
        instance: Объект или None.

    Returns:
        Тот же объект.
    """
    if instance is not None:
        session.expunge(instance)
    return instance


def _display_name(
    first_name: str | None,
    last_name: str | None,
    username: str | None,
) -> str | None:
    """Собирает короткое имя для /status.

    Args:
        first_name: Имя.
        last_name: Фамилия.
        username: username.

    Returns:
        Строка или None.
    """
    parts = [part for part in (first_name, last_name) if part]
    if parts:
        return " ".join(parts)
    return username
