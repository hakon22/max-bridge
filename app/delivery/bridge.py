"""Доставка сообщений. Текст для поиска Mini App пишется в индекс аккаунта."""

import asyncio
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from types import SimpleNamespace
from typing import Protocol

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import (
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    ReplyParameters,
)
from aiogram.types import Message as TelegramMessage
from pymax import Client
from pymax import Message as MaxMessage
from pymax.exceptions import ApiError, PyMaxError
from pymax.files import File, Photo, Video, VideoNote, Voice
from pymax.types.domain import (
    AudioAttachment,
    CallAttachment,
    ContactAttachment,
    FileAttachment,
    PhotoAttachment,
    PollAttachment,
    ShareAttachment,
    StickerAttachment,
    VideoAttachment,
)
from pymax.types.domain.enums import LinkType

from app.bot.links import chat_app_link
from app.catch_up import (
    SyncItem,
    advanced_cursor,
    chat_has_messages,
    next_history_from_time,
    page_reached_cursor,
    select_missed_messages,
    select_recent_messages,
)
from app.config import Settings
from app.constants import (
    CATCH_UP_SEND_DELAY_SECONDS,
    GENERAL_TOPIC_ID,
    HISTORY_IMPORT_LIMIT,
    HISTORY_IMPORT_SEND_DELAY_SECONDS,
    HISTORY_PAGE_SIZE,
    MEDIA_SIZE_LIMIT_BYTES,
    OWN_HISTORY_PREFIX,
    TELEGRAM_CAPTION_LIMIT,
    TELEGRAM_TEXT_LIMIT,
)
from app.logging import log
from app.max_chats import chat_for_incoming, load_account_chats
from app.max_runtime.message_edit import message_has_attachments
from app.max_runtime.reply_wire import fallback_quote, send_message_keeping_text
from app.media_cache import (
    MediaCache,
    MediaDownloadError,
    MediaTooLargeError,
    download_url,
    read_prefix,
)
from app.models import MaxChat, MessageDirection, TelegramUser
from app.phone import mask_phone
from app.repository import Repository
from app.text_chunks import split_text
from app.titles import is_max_service_chat, resolve_chat_title, topic_title
from app.voice import VoiceReceivePlan, looks_like_ogg, plan_voice_receive, telegram_voice_is_ogg
from app.webapp.search import index_row_from_max, message_index_ids


class HistoryImportNotice(Protocol):
    """Сообщает человеку, что выгрузка истории началась и закончилась."""

    async def started(self) -> None:
        """Импорт последних сообщений начался."""
        ...

    async def finished(self) -> None:
        """Импорт последних сообщений закончился."""
        ...


class DialogFailure(StrEnum):
    """Почему диалог по номеру не открылся."""

    NOT_IN_MAX = "NOT_IN_MAX"
    NOT_READY = "NOT_READY"
    FAILED = "FAILED"


@dataclass(frozen=True)
class DialogOpen:
    """Тема для диалога, который открыли по номеру."""

    ok: bool
    topic_id: int | None = None
    title: str | None = None
    imported: bool = False
    failure: DialogFailure | None = None
    chat_id: int | None = None


class Bridge:
    """Связывает один аккаунт MAX с его форумом в Telegram."""

    def __init__(
        self,
        repository: Repository,
        bot: Bot,
        settings: Settings,
        cache: MediaCache,
    ) -> None:
        """Собирает зависимости доставки.

        Args:
            repository: Служебные таблицы.
            bot: Уже созданный бот.
            settings: Каталог кэша и прочие параметры процесса.
            cache: Куда класть временные файлы.
        """
        self._repository = repository
        self._bot = bot
        self._settings = settings
        self._cache = cache
        self._tag = "Bridge"
        self._last_target = "-"
        self._topic_names: dict[tuple[int, int], str] = {}
        self._echo_ids: set[tuple[int, int]] = set()
        self._caption_edit_notices: set[tuple[int, int]] = set()
        self._sent_listener = None
        self._pending_refill: set[int] = set()
        self._importing = 0
        self._cached_username: str | None = None
        self._bot_username_loaded = False

    async def catch_up(
        self,
        account_id: int,
        client: Client,
        notice: HistoryImportNotice | None = None,
    ) -> None:
        """После входа досылает пропущенное и при необходимости забирает историю.

        Список login неполный, поэтому сначала долистывается CHATS_LIST и
        чаты из папок. Дальше берутся только чаты, где уже есть сообщения.
        Курсора ещё нет — последние сообщения, включая свои.
        Курсор есть — всё, что новее, без потолка. Если группа привязана, а
        темы ещё нет, те же последние сообщения уходят в тему.

        Args:
            account_id: max_account.id.
            client: Уже вошедший клиент PyMax.
            notice: Куда сообщить о начале и конце импорта. Догон без импорта молчит.
        """
        me = _own_id(client)
        user = await self._owner(account_id)
        forum_id = user.forum_chat_id if user is not None else None
        login_count = len(client.chats or [])
        stored_titles = await _stored_topic_titles(self._repository, account_id)
        chats = await load_account_chats(client)
        log.info(
            self._tag,
            "список чатов MAX",
            f"login={login_count}",
            f"full={len(chats)}",
        )
        jobs: list[tuple[object, object]] = []
        for chat in chats:
            if not chat_has_messages(chat):
                _log_import(chat, "skip", "no_messages", 0, 0, target="-")
                continue
            title = await self._titled(client, chat)
            row = await self._repository.get_or_create_chat(
                account_id,
                chat.id,
                title,
                _chat_type(chat),
            )
            if forum_id is not None and self._bot is not None and row.telegram_topic_id:
                desired = topic_title(title)
                previous = stored_titles.get(int(chat.id))
                same = previous is not None and topic_title(previous) == desired
                if same:
                    self._topic_names[(forum_id, int(row.telegram_topic_id))] = desired
                else:
                    await self._reuse_topic(forum_id, row, desired)
            jobs.append((chat, row))

        will_import = False
        for chat, row in jobs:
            if await self._needs_history_import(chat, row, forum_id):
                will_import = True
                break
        if will_import and notice is not None:
            await self._tell_import(notice, "started")
        try:
            for chat, row in jobs:
                try:
                    await self._sync_chat(account_id, client, chat, row, me, forum_id)
                except Exception as error:
                    log.error(self._tag, "чат импорта сорвался", f"chat={chat.id}", error)
        finally:
            if will_import and notice is not None:
                await self._tell_import(notice, "finished")

    async def open_dialog(
        self,
        client: Client,
        account_id: int,
        forum_chat_id: int,
        phone: str,
    ) -> DialogOpen:
        """Находит человека по номеру, открывает диалог и создаёт тему.

        Регистрации нового аккаунта MAX здесь нет: номер должен уже быть в MAX.

        Args:
            client: Вошедший клиент.
            account_id: max_account.id.
            forum_chat_id: Супергруппа, куда вешать тему.
            phone: Уже нормализованный номер.

        Returns:
            id темы или причина, почему диалог не открылся.
        """
        try:
            contact = await client.search_by_phone(phone)
        except (ApiError, PyMaxError) as error:
            log.warning(
                self._tag,
                "номер не найден в MAX",
                mask_phone(phone),
                getattr(error, "error", "") or "",
            )
            return DialogOpen(False, failure=DialogFailure.NOT_IN_MAX)
        except Exception as error:
            log.error(self._tag, "поиск по номеру не удался", mask_phone(phone), error)
            return DialogOpen(False, failure=DialogFailure.FAILED)

        return await self.open_known_contact(client, account_id, forum_chat_id, contact)

    async def open_known_contact(
        self,
        client: Client,
        account_id: int,
        forum_chat_id: int | None,
        contact: object,
    ) -> DialogOpen:
        """Открывает диалог с уже известным контактом и, если есть форум, тему.

        Args:
            client: Вошедший клиент.
            account_id: max_account.id.
            forum_chat_id: Супергруппа или None, если темы пока некуда вешать.
            contact: Пользователь MAX.

        Returns:
            id чата и, когда форум привязан, id темы.
        """
        me = _own_id(client)
        peer_id = getattr(contact, "id", None)
        if me is None or contact is None or peer_id is None:
            return DialogOpen(False, failure=DialogFailure.NOT_READY)
        try:
            added = await client.add_contact(peer_id)
            if added is not None:
                contact = added
                peer_id = getattr(contact, "id", None) or peer_id
        except Exception:
            log.warning(self._tag, "контакт не добавился", peer_id)

        chat_id = client.get_chat_id(me, peer_id)
        existing = await self._lookup_dialog(client, chat_id)
        title = (
            await self._titled(client, existing)
            if existing is not None
            else resolve_chat_title(None, _person_name(contact), chat_id)
        )
        row = await self._repository.get_or_create_chat(
            account_id,
            chat_id,
            title,
            "DIALOG",
        )
        if forum_chat_id is None:
            return DialogOpen(True, title=title, chat_id=chat_id)
        had_no_topic = row.telegram_topic_id is None
        try:
            topic_id = await self._ensure_topic(forum_chat_id, row, title)
        except (TelegramBadRequest, TelegramForbiddenError) as error:
            log.warning(self._tag, "тему диалога не создал", str(error))
            return DialogOpen(False, failure=DialogFailure.FAILED, title=title, chat_id=chat_id)

        imported = False
        if existing is not None and chat_has_messages(existing):
            await self._import_recent(
                account_id,
                client,
                existing,
                row.id,
                me,
                track_cursor=row.last_sync_message_id is None,
            )
            imported = had_no_topic
        return DialogOpen(
            True,
            topic_id=topic_id,
            title=title,
            imported=imported,
            chat_id=chat_id,
        )

    async def _sync_chat(
        self,
        account_id: int,
        client: Client,
        chat: object,
        row: object,
        me: int | None,
        forum_id: int | None,
    ) -> None:
        """Догоняет один чат и, если надо, переносит последние сообщения в тему.

        Args:
            account_id: max_account.id.
            client: Клиент MAX.
            chat: Чат из client.chats.
            row: Строка max_chat на начало прохода.
            me: Свой id.
            forum_id: Супергруппа или None.
        """
        had_no_topic = getattr(row, "telegram_topic_id", None) is None
        cursor = getattr(row, "last_sync_message_id", None)
        decision = "skip"
        reason = "cursor"
        loaded = 0
        delivered = 0
        target = "-"
        if forum_id is None:
            await self._sync_without_forum(account_id, client, chat, row, me, cursor)
            return
        try:
            if cursor is None:
                decision = "import"
                reason = "history"
                loaded, delivered, target = await self._import_recent(
                    account_id,
                    client,
                    chat,
                    row.id,
                    me,
                    track_cursor=True,
                )
                if loaded == 0:
                    reason = "empty_history"
                fresh = await self._repository.get_or_create_chat(
                    account_id,
                    chat.id,
                    await self._titled(client, chat),
                    _chat_type(chat),
                )
                last_id = _last_message_id(chat)
                fresh_cursor = fresh.last_sync_message_id or 0
                if last_id is not None and last_id > fresh_cursor:
                    await self._catch_up_chat(account_id, client, chat, fresh.id, fresh_cursor, me)
                if forum_id is None or not had_no_topic:
                    return
                if fresh.telegram_topic_id is not None:
                    return
            else:
                last_id = _last_message_id(chat)
                if last_id is not None and last_id > cursor:
                    await self._catch_up_chat(account_id, client, chat, row.id, cursor, me)

            if forum_id is None:
                reason = "no_forum"
                return
            fresh = await self._repository.get_or_create_chat(
                account_id,
                chat.id,
                await self._titled(client, chat),
                _chat_type(chat),
            )
            floor = await self._backfill_floor(chat, fresh, forum_id, had_no_topic)
            if floor is None:
                reason = "topic_exists"
                return
            decision = "import"
            reason = "backfill"
            loaded, delivered, target = await self._import_recent(
                account_id,
                client,
                chat,
                fresh.id,
                me,
                track_cursor=False,
                floor=floor,
            )
            if loaded == 0:
                reason = "empty_history"
        finally:
            requested = HISTORY_IMPORT_LIMIT if decision == "import" else None
            _log_import(
                chat,
                decision,
                reason,
                loaded,
                delivered,
                target=target,
                requested=requested,
            )

    async def _needs_history_import(self, chat: object, row: object, forum_id: int | None) -> bool:
        """Надо ли заранее сказать человеку, что история сейчас поедет.

        Args:
            chat: Чат MAX.
            row: Строка max_chat.
            forum_id: Супергруппа или None.

        Returns:
            True, если будет импорт последних сообщений, а не только догон.
        """
        if forum_id is None:
            return False
        if getattr(row, "last_sync_message_id", None) is None:
            return True
        floor = await self._backfill_floor(
            chat,
            row,
            forum_id,
            getattr(row, "telegram_topic_id", None) is None,
        )
        return floor is not None

    async def _backfill_floor(
        self,
        chat: object,
        row: object,
        forum_id: int,
        had_no_topic: bool,
    ) -> int | None:
        """С какого id MAX копировать хвост в уже существующую тему.

        Новая тема получает весь хвост. Если в тему уже что-то уходило,
        повторно шлются только сообщения новее последнего доставленного id.
        Когда хвост уже покрыт, перенос не запускается.

        Args:
            chat: Чат MAX.
            row: Строка max_chat.
            forum_id: Супергруппа.
            had_no_topic: Темы не было на начало прохода.

        Returns:
            Нижняя граница id (сообщения строго больше неё) или None.
        """
        if had_no_topic or getattr(row, "telegram_topic_id", None) is None:
            return 0
        linked = await self._repository.max_linked_message_id(row.id, forum_id)
        if linked is None:
            return 0
        last_id = _last_message_id(chat)
        if last_id is None or last_id <= linked:
            return None
        return linked

    async def _import_recent(
        self,
        account_id: int,
        client: Client,
        chat: object,
        chat_row_id: int,
        me: int | None,
        *,
        track_cursor: bool,
        floor: int = 0,
    ) -> tuple[int, int, str]:
        """Кладёт в Telegram последние сообщения одного чата.

        Args:
            account_id: max_account.id.
            client: Клиент MAX.
            chat: Чат со списком, откуда взять id.
            chat_row_id: max_chat.id.
            me: Свой id. В импорте свои сообщения не отбрасываются.
            track_cursor: Двигать курсор. Для повторного переноса в тему — нет,
                курсор уже стоит на хвосте и не должен перескочить дырку.
            floor: Уже доставленные id не больше этого числа пропускаются.

        Returns:
            Сколько сообщений прочитали, сколько легло в Telegram и куда:
            форум с темой или личка.
        """
        self._importing += 1
        try:
            return await self._import_recent_now(
                account_id,
                client,
                chat,
                chat_row_id,
                me,
                track_cursor=track_cursor,
                floor=floor,
            )
        finally:
            self._importing -= 1

    async def _import_recent_now(
        self,
        account_id: int,
        client: Client,
        chat: object,
        chat_row_id: int,
        me: int | None,
        *,
        track_cursor: bool,
        floor: int = 0,
    ) -> tuple[int, int, str]:
        """Кладёт хвост в тему. Счётчик импорта уже увеличен вызывающим кодом.

        Args:
            account_id: max_account.id.
            client: Клиент MAX.
            chat: Чат со списком, откуда взять id.
            chat_row_id: max_chat.id.
            me: Свой id.
            track_cursor: Двигать курсор.
            floor: Уже доставленные id не больше этого числа пропускаются.

        Returns:
            Сколько прочитали, сколько легло в Telegram и куда.
        """
        try:
            history = await self._load_recent(client, chat.id, HISTORY_IMPORT_LIMIT)
        except Exception as error:
            log.error(self._tag, "не прочиталась история", f"chat={chat.id}", error)
            return 0, 0, "skip:history_error"
        if not history:
            return 0, 0, "skip:empty_history"
        target = await self._open_import_topic(account_id, client, chat)
        chosen = select_recent_messages(
            [SyncItem(item.id, item.time, item.sender) for item in history],
            HISTORY_IMPORT_LIMIT,
        )
        chosen = [item for item in chosen if item.message_id > floor]
        if not chosen:
            return len(history), 0, "skip:already_delivered"
        cursor = 0
        if track_cursor:
            fresh = await self._repository.get_or_create_chat(
                account_id,
                chat.id,
                None,
                None,
            )
            cursor = fresh.last_sync_message_id or 0
        delivered, targets = await self._deliver_missed(
            account_id,
            client,
            chat_row_id,
            cursor,
            history,
            chosen,
            history_import=True,
            force_silent=True,
            delay=HISTORY_IMPORT_SEND_DELAY_SECONDS,
            track_cursor=track_cursor,
        )
        if targets:
            target = ",".join(targets)
        return len(chosen), delivered, target

    async def _open_import_topic(self, account_id: int, client: Client, chat: object) -> str:
        """Создаёт тему форума до отправки, если группа уже привязана.

        Раньше тема появлялась только побочным эффектом отправки. Сообщение
        истории без chat_id закрывалось как доставленное и тему не создавало.

        Args:
            account_id: max_account.id.
            client: Клиент MAX.
            chat: Чат, для которого читаем историю. id 0 — «Избранное».

        Returns:
            Куда рассчитываем писать: форум с темой или личка.
        """
        user = await self._owner(account_id)
        if user is None:
            return "skip:no_user"
        if user.forum_chat_id is None or self._bot is None:
            return f"dm:{user.telegram_id}"
        title = await self._titled(client, chat)
        row = await self._repository.get_or_create_chat(
            account_id,
            chat.id,
            title,
            _chat_type(chat),
        )
        try:
            topic_id = await self._ensure_topic(user.forum_chat_id, row, title)
        except Exception as error:
            log.error(self._tag, "тему импорта не создал", f"chat={chat.id}", error)
            return "skip:topic_error"
        return _delivery_target(user.forum_chat_id, topic_id, forum=True)

    async def _catch_up_chat(
        self,
        account_id: int,
        client: Client,
        chat: object,
        chat_row_id: int,
        cursor: int,
        me: int | None,
    ) -> None:
        """Досылает всё, что новее курсора. Потолка по числу сообщений нет.

        Args:
            account_id: max_account.id.
            client: Клиент MAX.
            chat: Чат.
            chat_row_id: max_chat.id.
            cursor: Уже закрытый id.
            me: Свой id. Свои сообщения в догон не входят.
        """
        try:
            history = await self._load_history(client, chat.id, cursor)
        except Exception as error:
            log.error(self._tag, "не прочиталась история", f"chat={chat.id}", error)
            return
        chosen = select_missed_messages(
            [SyncItem(item.id, item.time, item.sender) for item in history],
            cursor,
            me,
        )
        await self._deliver_missed(
            account_id,
            client,
            chat_row_id,
            cursor,
            history,
            chosen,
            delay=CATCH_UP_SEND_DELAY_SECONDS,
        )

    async def _deliver_missed(
        self,
        account_id: int,
        client: Client,
        chat_row_id: int,
        cursor: int,
        history: list[MaxMessage],
        chosen: list[SyncItem],
        *,
        history_import: bool = False,
        force_silent: bool = False,
        delay: float | None = None,
        track_cursor: bool = True,
    ) -> tuple[int, list[str]]:
        """Шлёт выбранные сообщения по порядку.

        Курсор двигается только по закрытой цепочке и только когда track_cursor.
        Обрыв на середине не перескакивает недоставленное.

        Args:
            account_id: max_account.id.
            client: Клиент MAX.
            chat_row_id: max_chat.id.
            cursor: Курсор на начало.
            history: Страницы истории, из которых взяты сообщения.
            chosen: Что слать, уже по времени.
            history_import: Свои сообщения тоже слать и без звука.
            force_silent: disable_notification, даже если тема со звуком.
            delay: Пауза между сообщениями.
            track_cursor: Записывать курсор после каждой закрытой цепочки.

        Returns:
            Сколько сообщений легло в Telegram и подписи мест (форум или личка).
        """
        by_id = {item.id: item for item in history}
        pending_ids = [item.message_id for item in chosen]
        resolved: set[int] = set()
        sent = 0
        targets: list[str] = []
        pause = CATCH_UP_SEND_DELAY_SECONDS if delay is None else delay
        for index, item in enumerate(chosen):
            if index > 0 and pause:
                await asyncio.sleep(pause)
            message = by_id.get(item.message_id)
            if message is None:
                break
            delivered = await self.forward_max_message(
                account_id,
                client,
                message,
                advance_cursor=False,
                history_import=history_import,
                force_silent=force_silent,
            )
            if not delivered:
                log.warning(
                    self._tag,
                    "догон остановился, курсор не перескочил сообщение",
                    f"max_message={item.message_id}",
                )
                break
            placed = _placed_target(self._last_target)
            if placed:
                sent += 1
                if self._last_target not in targets:
                    targets.append(self._last_target)
            if not track_cursor:
                continue
            resolved.add(item.message_id)
            new_cursor = advanced_cursor(cursor, pending_ids, resolved)
            if new_cursor > cursor:
                await self._repository.mark_seen(chat_row_id, new_cursor)
                cursor = new_cursor
        return sent, targets

    async def _lookup_dialog(self, client: Client, chat_id: int):
        """Ищет уже существующий диалог. Отсутствие чата — не ошибка номера.

        id 0 — «Избранное» и одновременно признак «все чаты» в CHAT_INFO,
        поэтому его не запрашивают отдельно: берётся только то, что уже в списке.

        Args:
            client: Клиент MAX.
            chat_id: id, посчитанный по двум пользователям.

        Returns:
            Чат или None, если переписки ещё не было.
        """
        found = _find_chat(client, chat_id)
        if found is not None or chat_id == 0:
            return found
        try:
            return await client.get_chat(chat_id)
        except (ApiError, PyMaxError):
            return None

    async def _tell_import(self, notice: HistoryImportNotice, phase: str) -> None:
        """Зовёт уведомление и не даёт сбою рассылки оборвать доставку.

        Args:
            notice: Куда писать.
            phase: started или finished.
        """
        try:
            if phase == "started":
                await notice.started()
            else:
                await notice.finished()
        except Exception as error:
            log.error(self._tag, "не сообщил об импорте истории", error)

    async def forward_max_message(
        self,
        account_id: int,
        client: Client,
        message: MaxMessage,
        *,
        advance_cursor: bool = True,
        history_import: bool = False,
        force_silent: bool = False,
        origin: str | None = None,
    ) -> bool:
        """Кладёт входящее сообщение MAX в тему форума.

        Args:
            account_id: max_account.id.
            client: Клиент, из которого пришло событие.
            message: Сообщение PyMax. id чата, сообщения и отправителя
                могут прийти числом или десятичной строкой.
            advance_cursor: False на догоне: курсор двигает вызывающий код,
                чтобы не перескочить ещё не отправленное.
            history_import: Это хвост истории. Свои сообщения не выбрасываются,
                а помечаются префиксом. Повторно в тот же чат Telegram не шлётся.
            force_silent: Без звука, даже если у темы звук включён.
            origin: ``webapp``, если сообщение только что ушло из Mini App.
                Успешная доставка в тему пишется как reason=webapp_own.
                Без привязанной группы своё сообщение не уведомляет.

        Returns:
            True, если сообщение закрыто: ушло в Telegram, уже было там,
            своё или пустое. False — отправка не удалась, курсор трогать нельзя.
        """
        self._last_target = "skip:no_chat_id"
        live = not history_import
        max_chat_id = _stick_int(message, "chat_id")
        max_id = _stick_int(message, "id")
        _stick_int(message, "sender")
        if max_chat_id is None:
            log.warning(self._tag, "у сообщения нет чата", f"max_message={max_id}")
            self._log_live(message, "skipped", "no_chat", live=live)
            return True
        if max_id is None:
            log.warning(self._tag, "у сообщения нет id", f"chat={max_chat_id}")
            self._log_live(message, "skipped", "no_id", live=live)
            return True
        await self._remember_search(account_id, message, max_chat_id)
        chat = await chat_for_incoming(client, max_chat_id)
        title = (
            await self._titled(client, chat)
            if chat is not None
            else resolve_chat_title(None, None, max_chat_id)
        )
        chat_type = _chat_type(chat) if chat is not None else None
        row = await self._repository.get_or_create_chat(
            account_id,
            max_chat_id,
            title,
            chat_type,
        )
        user = await self._owner(account_id)
        if user is None:
            self._log_live(message, "skipped", "no_user", live=live)
            return False
        destination = user.forum_chat_id if user.forum_chat_id is not None else user.telegram_id
        sender_id = _max_int(getattr(message, "sender", None))
        me = _max_int(_own_id(client))
        own = sender_id is not None and sender_id == me
        if origin == "webapp":
            own = True
        if history_import:
            if await self._repository.has_message_link_in_telegram(
                row.id,
                max_id,
                destination,
            ):
                await self._note_seen(row.id, max_id, advance_cursor)
                self._last_target = "skip:linked"
                return True
        else:
            # Курсор не заменяет пару id: сообщение новее курсора и сообщение,
            # которое курсор уже перескочил, но в тему не клал, оба идут в Telegram.
            if await self._repository.has_message_link(row.id, max_id):
                await self._note_seen(row.id, max_id, advance_cursor)
                self._last_target = "skip:linked"
                self._log_live(message, "skipped", "linked", live=live)
                return True
            if own and self._is_echo(message):
                await self._note_seen(row.id, max_id, advance_cursor)
                self._last_target = "skip:echo"
                self._log_live(message, "skipped", "echo", live=live)
                return True

        body = _compose_body(message, client, chat_type, as_own=own)
        reply_to = await self._reply_target(row.id, message, destination)
        quote = _reply_quote_line(message, client)
        if reply_to is None and quote:
            body = _prepend_quote(body, quote)
            quote = None
        if user.forum_chat_id is None:
            delivered = await self._notify_incoming(
                client,
                message,
                row,
                user,
                chat,
                own,
                advance_cursor,
                history_import=history_import,
            )
            reason = self._last_target.removeprefix("skip:")
            decision = "skipped" if self._last_target.startswith("skip:") else "delivered"
            self._log_live(message, decision, reason, live=live)
            return delivered
        if not body and not _file_attaches(message):
            await self._note_seen(row.id, max_id, advance_cursor)
            self._last_target = "skip:empty"
            self._log_live(message, "skipped", "empty", live=live)
            return True
        silent = True if force_silent else row.notifications_muted
        try:
            sent = await self._deliver(
                user,
                row,
                title,
                message,
                body,
                reply_to,
                silent,
                quote=quote,
            )
        except Exception as error:
            log.error(self._tag, "не ушло в Telegram", f"max_message={max_id}", error)
            self._last_target = "skip:telegram"
            self._log_live(message, "skipped", "telegram", live=live)
            return False
        if not sent:
            self._last_target = "skip:not_sent"
            self._log_live(message, "skipped", "not_sent", live=live)
            return False
        chat_id, message_ids = sent
        in_forum = user.forum_chat_id is not None and chat_id == user.forum_chat_id
        self._last_target = _delivery_target(
            chat_id,
            row.telegram_topic_id,
            forum=in_forum,
        )
        await self._repository.add_message_links(
            row.id,
            max_id,
            chat_id,
            message_ids,
            MessageDirection.INCOMING,
        )
        await self._note_seen(row.id, max_id, advance_cursor)
        await self._refill_new_topic(account_id, client, row, _own_id(client))
        if origin == "webapp" and in_forum:
            delivered_reason = "webapp_own"
        elif in_forum:
            delivered_reason = "forum"
        else:
            delivered_reason = "dm"
        self._log_live(message, "delivered", delivered_reason, live=live)
        return True

    async def _remember_search(
        self,
        account_id: int,
        message: object,
        chat_id: int,
        *,
        drop_empty: bool = False,
    ) -> None:
        """Кладёт текст сообщения в индекс поиска этого аккаунта.

        Args:
            account_id: max_account.id.
            message: Сообщение MAX.
            chat_id: Чат MAX.
            drop_empty: True только для правки, после которой искать нечего.
        """
        writer = getattr(self._repository, "remember_search_messages", None)
        if writer is None:
            return
        row = index_row_from_max(message, chat_id)
        if row is None:
            if not drop_empty:
                return
            ids = message_index_ids(message, chat_id)
            eraser = getattr(self._repository, "forget_search_messages", None)
            if ids is not None and eraser is not None:
                try:
                    await eraser(account_id, ids[0], [ids[1]])
                except Exception as error:
                    log.warning(self._tag, "индекс поиска не очистился", error)
            return
        try:
            await writer(account_id, [row])
        except Exception as error:
            log.warning(self._tag, "индекс поиска не записался", error)

    async def _note_seen(self, chat_row_id: int, message_id: int, advance_cursor: bool) -> None:
        """Двигает курсор, если это обычная доставка, а не шаг догонки.

        Args:
            chat_row_id: max_chat.id.
            message_id: id сообщения MAX.
            advance_cursor: False, пока догон сам собирает непрерывную цепочку.
        """
        if not advance_cursor:
            return
        number = _max_int(message_id)
        if number is None:
            return
        await self._repository.mark_seen(chat_row_id, number)

    def _log_live(self, message: object, decision: str, reason: str, *, live: bool) -> None:
        """Пишет решение по живому событию. Импорт истории сюда не входит.

        Args:
            message: Сообщение MAX.
            decision: delivered или skipped.
            reason: Почему так, без текста переписки.
            live: False, пока это шаг догона или импорта.
        """
        if not live:
            return
        log.info(
            self._tag,
            "событие",
            f"decision={decision}",
            f"reason={reason}",
            f"chat={getattr(message, 'chat_id', None)}",
            f"max_message={getattr(message, 'id', None)}",
            f"target={self._last_target}",
        )

    async def forward_max_edit(self, account_id: int, client: Client, message: MaxMessage) -> None:
        """Правит уже пересланный текст, если пара id сохранилась.

        Args:
            account_id: max_account.id.
            client: Клиент события.
            message: Новая версия сообщения.
        """
        if message.chat_id is None:
            return
        await self._remember_search(
            account_id,
            message,
            message.chat_id,
            drop_empty=True,
        )
        if not message.text:
            return
        user = await self._owner(account_id)
        if user is None or user.forum_chat_id is None:
            return
        row = await self._repository.get_or_create_chat(
            account_id,
            message.chat_id,
            None,
            None,
        )
        links = await self._repository.list_links_for_max_message(row.id, message.id)
        if not links:
            return
        link = links[0]
        text = message.text[:TELEGRAM_TEXT_LIMIT]
        try:
            await self._call(
                lambda: self._bot.edit_message_text(
                    text,
                    chat_id=link.telegram_chat_id,
                    message_id=link.telegram_message_id,
                )
            )
        except TelegramBadRequest:
            try:
                await self._call(
                    lambda: self._bot.edit_message_caption(
                        caption=text[:TELEGRAM_CAPTION_LIMIT],
                        chat_id=link.telegram_chat_id,
                        message_id=link.telegram_message_id,
                    )
                )
            except TelegramBadRequest as error:
                log.warning(self._tag, "правку в Telegram не приняли", error)

    async def forward_max_delete(
        self,
        account_id: int,
        chat_id: int,
        message_ids: list[int],
    ) -> None:
        """Удаляет в Telegram то, что удалили в MAX.

        Args:
            account_id: max_account.id.
            chat_id: Чат MAX.
            message_ids: Какие сообщения удалили.
        """
        eraser = getattr(self._repository, "forget_search_messages", None)
        if eraser is not None:
            await eraser(account_id, chat_id, message_ids)
        user = await self._owner(account_id)
        if user is None or user.forum_chat_id is None:
            return
        row = await self._repository.get_or_create_chat(account_id, chat_id, None, None)
        for message_id in message_ids:
            links = await self._repository.list_links_for_max_message(row.id, message_id)
            for link in links:
                try:
                    await self._bot.delete_message(link.telegram_chat_id, link.telegram_message_id)
                except TelegramBadRequest:
                    continue

    def remember_outgoing(self, chat_id: int, message_id: int) -> None:
        """Помечает сообщение, которое мы сами только что отправили в MAX.

        Эхо этого id не копируется в тему ещё раз: оно уже лежит в Telegram
        или придёт оттуда.

        Args:
            chat_id: Чат MAX.
            message_id: id, который вернул send_message.
        """
        self._echo_ids.add((int(chat_id), int(message_id)))

    def attach_sent(self, listener) -> None:
        """Куда отдавать сообщение из ответа opcode 64.

        Слушатель один: Mini App. Повторный вызов заменяет предыдущего.
        Без слушателя отправка в MAX и тема форума работают как раньше.

        Args:
            listener: Корутина ``(account_id, client, message, origin, kind)``.
        """
        self._sent_listener = listener

    async def publish_sent(
        self,
        account_id: int,
        client: object,
        message: object,
        *,
        origin: str,
        kind: str = "message",
    ) -> None:
        """Отдаёт свою отправку в Mini App. Сбой ленты не отменяет доставку в MAX.

        Args:
            account_id: max_account.id.
            client: Клиент, который отправил сообщение.
            message: Ответ opcode 64.
            origin: Откуда ушло: topic_own, topic_edit или другое имя пути.
            kind: message или edit.
        """
        listener = self._sent_listener
        if listener is None:
            return
        try:
            await listener(account_id, client, message, origin, kind)
        except Exception as error:
            log.error(
                self._tag,
                "Mini App не приняла свою отправку",
                f"reason={origin}",
                error,
            )

    def _is_echo(self, message: MaxMessage) -> bool:
        """Это ответ MAX на отправку из темы, а не новое своё сообщение.

        Args:
            message: Входящее событие.

        Returns:
            True, если id уже в списке только что отправленных.
        """
        if message.chat_id is None:
            return False
        key = (int(message.chat_id), int(message.id))
        if key not in self._echo_ids:
            return False
        self._echo_ids.discard(key)
        return True

    async def forward_telegram_message(
        self,
        client: Client,
        account_id: int,
        max_chat_id: int,
        message: TelegramMessage,
    ) -> None:
        """Отправляет ответ из темы в чат MAX.

        Args:
            client: Клиент этого аккаунта.
            account_id: max_account.id.
            max_chat_id: Куда слать в MAX.
            message: Сообщение из темы.
        """
        row = await self._repository.get_chat_by_topic(account_id, message.message_thread_id or 0)
        if row is None:
            await message.answer("Эта тема не привязана к чату MAX.")
            return
        text = _telegram_text(message)
        reply_to = await self._max_reply_target(message)
        path: Path | None = None
        try:
            attachment, path = await self._telegram_attachment(message)
            if text is None and attachment is None:
                await message.answer("Такое сообщение в MAX не отправить. Нужен текст или файл.")
                return
            sent = await send_message_keeping_text(
                client,
                chat_id=max_chat_id,
                text=text,
                reply_to=reply_to,
                attachments=[attachment] if attachment is not None else None,
                quote=_telegram_reply_quote(message) if reply_to is not None else None,
            )
            sent_id = int(sent.id)
            self.remember_outgoing(max_chat_id, sent_id)
        except Exception as error:
            log.error(self._tag, "не ушло в MAX", f"telegram_message={message.message_id}", error)
            await message.answer("Сообщение не доставлено в MAX. Попробуйте ещё раз.")
            return
        finally:
            if path is not None:
                self._cache.remove(path)
        await self._repository.add_message_links(
            row.id,
            sent_id,
            message.chat.id,
            [message.message_id],
            MessageDirection.OUTGOING,
        )
        await self._repository.mark_seen(row.id, sent_id)
        _bind_sent_chat(sent, max_chat_id)
        await self.publish_sent(account_id, client, sent, origin="topic_own")

    async def forward_telegram_edit(
        self,
        client: Client,
        account_id: int,
        message: TelegramMessage,
    ) -> None:
        """Правит в MAX текстовое сообщение без вложений из этой темы.

        Args:
            client: Клиент аккаунта.
            account_id: max_account.id.
            message: Отредактированное сообщение Telegram.
        """
        link = await self._repository.find_link_by_telegram(message.chat.id, message.message_id)
        if link is None or link.direction != MessageDirection.OUTGOING:
            return
        text = _telegram_text(message)
        if not text:
            return
        row = await self._repository.get_chat_by_topic(account_id, message.message_thread_id or 0)
        if row is None:
            return
        getter = getattr(client, "get_message", None)
        if getter is None:
            log.warning(self._tag, "правку темы не сверили: нет get_message")
            return
        try:
            current = await getter(row.max_chat_id, int(link.max_message_id))
        except Exception as error:
            log.warning(self._tag, "сообщение для правки темы не прочиталось", error)
            return
        if current is None:
            return
        if message_has_attachments(current):
            await self._refuse_topic_caption_edit(message)
            return
        editor = getattr(client, "edit_message", None)
        if editor is None:
            log.warning(self._tag, "правку темы не отправили: нет edit_message")
            return
        try:
            edited = await editor(
                row.max_chat_id,
                int(link.max_message_id),
                text=text,
            )
        except Exception as error:
            log.warning(self._tag, "MAX не принял правку", error)
            return
        if edited is None or getattr(edited, "id", None) is None:
            return
        _bind_sent_chat(edited, row.max_chat_id)
        await self.publish_sent(
            account_id,
            client,
            edited,
            origin="topic_edit",
            kind="edit",
        )

    async def _refuse_topic_caption_edit(self, message: TelegramMessage) -> None:
        """Пишет в тему, что подпись у медиа в MAX не правится. Один раз на сообщение.

        Args:
            message: Отредактированное сообщение Telegram.
        """
        key = (int(message.chat.id), int(message.message_id))
        if key in self._caption_edit_notices:
            return
        try:
            await self._send_text(
                message.chat.id,
                message.message_thread_id,
                "Подпись у медиа в MAX изменить нельзя — правка не отправлена.",
                message.message_id,
                False,
            )
        except Exception as error:
            log.warning(self._tag, "отказ правки подписи не ушёл в тему", error)
            return
        self._caption_edit_notices.add(key)

    async def set_muted(self, account_id: int, topic_id: int, muted: bool) -> bool:
        """Меняет звук темы. Сообщения при этом продолжают приходить.

        Args:
            account_id: max_account.id.
            topic_id: message_thread_id.
            muted: Выключить звук.

        Returns:
            False, если тема не наша.
        """
        row = await self._repository.get_chat_by_topic(account_id, topic_id)
        if row is None:
            return False
        await self._repository.set_muted(row.id, muted)
        return True

    async def _sync_without_forum(
        self,
        account_id: int,
        client: Client,
        chat: object,
        row: object,
        me: int | None,
        cursor: int | None,
    ) -> None:
        """Без группы историю не копирует. Курсор прыгает в хвост, дырку догоняет коротко.

        Args:
            account_id: max_account.id.
            client: Клиент MAX.
            chat: Чат.
            row: Строка max_chat.
            me: Свой id.
            cursor: Уже закрытый id или None.
        """
        last_id = _last_message_id(chat)
        if cursor is None:
            if last_id is not None:
                await self._repository.mark_seen(row.id, last_id)
            _log_import(chat, "skip", "notify_only", 0, 0, target="dm")
            return
        if last_id is not None and last_id > cursor:
            await self._catch_up_chat(account_id, client, chat, row.id, cursor, me)
        _log_import(chat, "skip", "notify_only", 0, 0, target="-")

    async def _notify_incoming(
        self,
        client: Client,
        message: MaxMessage,
        row: MaxChat,
        user: TelegramUser,
        chat: object | None,
        own: bool,
        advance_cursor: bool,
        *,
        history_import: bool,
    ) -> bool:
        """Одно короткое уведомление в личку. Файлы не скачивает.

        Свои сообщения, уже прочитанные на другом устройстве и хвост истории
        молчат. Звук темы, если он выключен, остаётся выключенным.

        Args:
            client: Клиент MAX.
            message: Входящее сообщение.
            row: Строка чата.
            user: Владелец.
            chat: Чат или None.
            own: Сообщение наше.
            advance_cursor: Двигать курсор.
            history_import: Это перенос хвоста, его в личку не шлём.

        Returns:
            True, если событие закрыто.
        """
        if own:
            quiet = "own"
        elif history_import:
            quiet = "history"
        elif _read_by_owner(chat, message, _own_id(client)):
            quiet = "read"
        else:
            quiet = ""
        if quiet:
            await self._note_seen(row.id, message.id, advance_cursor)
            self._last_target = f"skip:{quiet}"
            return True
        text = _notification_text(message, client, chat)
        if not text:
            await self._note_seen(row.id, message.id, advance_cursor)
            self._last_target = "skip:empty"
            return True
        markup = await self._open_chat_markup(message.chat_id)
        silent = bool(getattr(row, "notifications_muted", False))
        try:
            sent = await self._call(
                lambda: self._bot.send_message(
                    chat_id=user.telegram_id,
                    text=text,
                    disable_notification=silent,
                    reply_markup=markup,
                )
            )
        except Exception as error:
            log.error(self._tag, "уведомление не ушло", f"max_message={message.id}", error)
            self._last_target = "skip:telegram"
            return False
        self._last_target = f"dm:{user.telegram_id}"
        linked = _max_int(getattr(message, "id", None))
        await self._repository.add_message_links(
            row.id,
            linked if linked is not None else message.id,
            user.telegram_id,
            [sent.message_id],
            MessageDirection.INCOMING,
        )
        await self._note_seen(row.id, message.id, advance_cursor)
        return True

    async def _open_chat_markup(self, chat_id: int | None) -> InlineKeyboardMarkup | None:
        """Кнопка «Открыть» на этот чат в Mini App.

        Args:
            chat_id: Чат MAX.

        Returns:
            Клавиатура или None, если имени бота нет.
        """
        if chat_id is None:
            return None
        link = chat_app_link(await self._bot_username(), chat_id)
        if link is None:
            return None
        button = InlineKeyboardButton(text="Открыть", url=link)
        return InlineKeyboardMarkup(inline_keyboard=[[button]])

    async def _bot_username(self) -> str | None:
        """username бота без собаки. Спрашивает Telegram один раз.

        Returns:
            Имя или None.
        """
        if self._bot_username_loaded:
            return self._cached_username
        self._bot_username_loaded = True
        getter = getattr(self._bot, "get_me", None)
        if getter is None:
            return None
        try:
            me = await getter()
        except Exception as error:
            log.warning(self._tag, "имя бота не прочиталось", type(error).__name__)
            return None
        name = getattr(me, "username", None)
        self._cached_username = str(name).lstrip("@") if name else None
        return self._cached_username

    async def _deliver(
        self,
        user: TelegramUser,
        row: MaxChat,
        title: str,
        message: MaxMessage,
        body: str,
        reply_to: int | None,
        silent: bool,
        quote: str | None = None,
    ) -> tuple[int, list[int]] | None:
        """Пишет в тему, а если форума нет или он не пустил — в личку.

        Args:
            user: Владелец аккаунта.
            row: Строка чата.
            title: Имя темы.
            message: Сообщение MAX.
            body: Уже собранный текст.
            reply_to: Telegram id, на которое ответить.
            silent: Без звука.
            quote: Цитата, если связь ответа Telegram не примет.

        Returns:
            Чат Telegram и id отправленных сообщений.
        """
        if user.forum_chat_id is not None:
            try:
                return await self._post_in_forum(
                    user, row, title, message, body, reply_to, silent, quote
                )
            except TelegramBadRequest as error:
                if _topic_missing(error):
                    log.warning(
                        self._tag,
                        "тема удалена, создаю заново",
                        f"topic={row.telegram_topic_id}",
                        str(error),
                    )
                    await self._forget_topic(user.forum_chat_id, row)
                    try:
                        return await self._post_in_forum(
                            user, row, title, message, body, reply_to, silent, quote
                        )
                    except (TelegramBadRequest, TelegramForbiddenError) as again:
                        log.warning(self._tag, "новую тему не создал", str(again))
                        return None
                log.warning(self._tag, "форум не принял сообщение, пишу в личку", error)
                body = _prepend_quote(body, quote)
                body = f"Не смог написать в тему «{title}».\n{body}".strip()
            except TelegramForbiddenError as error:
                log.warning(self._tag, "форум не принял сообщение, пишу в личку", error)
                body = _prepend_quote(body, quote)
                body = f"Не смог написать в тему «{title}».\n{body}".strip()
        ids = await self._send_content(user.telegram_id, None, message, body, None, silent)
        return user.telegram_id, ids

    async def _post_in_forum(
        self,
        user: TelegramUser,
        row: MaxChat,
        title: str,
        message: MaxMessage,
        body: str,
        reply_to: int | None,
        silent: bool,
        quote: str | None = None,
    ) -> tuple[int, list[int]]:
        """Пишет в тему. Если тема только что создана, потом в неё дольётся хвост.

        Args:
            user: Владелец аккаунта.
            row: Строка чата.
            title: Имя темы.
            message: Сообщение MAX.
            body: Уже собранный текст.
            reply_to: Telegram id, на которое ответить.
            silent: Без звука.
            quote: Цитата, если связь ответа Telegram не примет.

        Returns:
            Чат форума и id отправленных сообщений.
        """
        before = getattr(row, "telegram_topic_id", None)
        topic_id = await self._ensure_topic(user.forum_chat_id, row, title)
        ids = await self._send_content(
            user.forum_chat_id,
            topic_id,
            message,
            body,
            reply_to,
            silent,
            quote,
        )
        if before != topic_id and getattr(row, "id", None) is not None:
            self._pending_refill.add(int(row.id))
        return user.forum_chat_id, ids

    async def _refill_new_topic(
        self,
        account_id: int,
        client: Client,
        row: MaxChat,
        me: int | None,
    ) -> None:
        """После новой темы копирует в неё последние сообщения.

        Вызов из уже идущего импорта ничего не добавляет: тот импорт сам шлёт хвост.
        Сообщение, которое только что легло в тему, повторно не уходит.

        Args:
            account_id: max_account.id.
            client: Клиент MAX.
            row: Строка чата с уже новой темой.
            me: Свой id.
        """
        row_id = getattr(row, "id", None)
        if not isinstance(row_id, int) or row_id not in self._pending_refill:
            return
        self._pending_refill.discard(row_id)
        if self._importing:
            return
        chat_id = getattr(row, "max_chat_id", None)
        if chat_id is None:
            return
        try:
            chat = await self._lookup_dialog(client, int(chat_id))
            if chat is None:
                chat = SimpleNamespace(id=int(chat_id))
            await self._import_recent(
                account_id,
                client,
                chat,
                row_id,
                me,
                track_cursor=False,
            )
        except Exception as error:
            log.error(self._tag, "хвост в новую тему не ушёл", f"chat={chat_id}", error)

    async def _forget_topic(self, forum_chat_id: int, row: MaxChat) -> None:
        """Стирает номер удалённой темы, кэш имени и пары id этого чата.

        Args:
            forum_chat_id: Супергруппа.
            row: Строка чата.
        """
        topic_id = getattr(row, "telegram_topic_id", None)
        if topic_id is not None:
            self._topic_names.pop((forum_chat_id, int(topic_id)), None)
        row.telegram_topic_id = None
        row_id = getattr(row, "id", None)
        if row_id is None:
            return
        clear_topic = getattr(self._repository, "clear_topic", None)
        if clear_topic is not None:
            await clear_topic(row_id)
        clear_links = getattr(self._repository, "clear_message_links", None)
        if clear_links is not None:
            await clear_links(row_id)

    async def _ensure_topic(self, forum_chat_id: int, row: MaxChat, title: str) -> int:
        """Создаёт тему при первом сообщении чата.

        Если для этого чата MAX тема уже записана и она ещё есть в группе,
        вторая не создаётся: имя обновляется через editForumTopic.

        Args:
            forum_chat_id: Супергруппа.
            row: Строка чата.
            title: Имя темы.

        Returns:
            message_thread_id.
        """
        name = topic_title(title)
        if row.telegram_topic_id and await self._reuse_topic(forum_chat_id, row, name):
            return int(row.telegram_topic_id)
        created = await self._call(lambda: self._bot.create_forum_topic(forum_chat_id, name=name))
        await self._repository.set_topic(row.id, created.message_thread_id)
        row.telegram_topic_id = created.message_thread_id
        self._topic_names[(forum_chat_id, int(created.message_thread_id))] = name
        return created.message_thread_id

    async def _reuse_topic(self, forum_chat_id: int, row: MaxChat, name: str) -> bool:
        """Оставляет уже известную тему и подписывает её заново.

        Args:
            forum_chat_id: Супергруппа.
            row: Строка с telegram_topic_id.
            name: Какое имя должно быть у темы.

        Returns:
            False, если темы в группе уже нет и её надо создать заново.
        """
        topic_id = row.telegram_topic_id
        if topic_id is None:
            return False
        key = (forum_chat_id, int(topic_id))
        if self._topic_names.get(key) == name:
            return True
        try:
            await self._bot.edit_forum_topic(forum_chat_id, topic_id, name=name)
            self._topic_names[key] = name
        except TelegramBadRequest as error:
            if _topic_unchanged(error):
                log.debug(self._tag, "имя темы уже такое", f"topic={topic_id}")
                self._topic_names[key] = name
                return True
            if _topic_missing(error):
                log.warning(self._tag, "тема пропала, создам заново", f"topic={topic_id}")
                await self._forget_topic(forum_chat_id, row)
                return False
            log.warning(self._tag, "имя темы не обновилось", f"topic={topic_id}", str(error))
        except TelegramForbiddenError as error:
            log.warning(self._tag, "нет права переименовать тему", f"topic={topic_id}", str(error))
        return True

    async def refresh_topic_title(
        self,
        account_id: int,
        max_chat_id: int,
        title: str,
        chat_type: str | None,
    ) -> None:
        """Обновляет имя чата в базе и, если тема уже есть, в форуме.

        Новую тему из-за смены имени не создаёт: её по-прежнему открывает первое сообщение.

        Args:
            account_id: max_account.id.
            max_chat_id: Чат MAX.
            title: Новая подпись.
            chat_type: DIALOG, CHAT или CHANNEL.
        """
        cleaned = topic_title(title)
        row = await self._repository.get_or_create_chat(account_id, max_chat_id, cleaned, chat_type)
        if row is None or row.telegram_topic_id is None or self._bot is None:
            return
        user = await self._owner(account_id)
        if user is None or user.forum_chat_id is None:
            return
        await self._reuse_topic(user.forum_chat_id, row, cleaned)

    async def remove_forum_topics(self, forum_chat_id: int, chats: list) -> None:
        """Удаляет темы форума, которые бот создал для чатов аккаунта.

        Уже удалённая тема и отсутствие права не прерывают отвязку.

        Args:
            forum_chat_id: Супергруппа.
            chats: Строки max_chat с telegram_topic_id.
        """
        for chat in chats:
            topic_id = getattr(chat, "telegram_topic_id", None)
            if topic_id is None or int(topic_id) == GENERAL_TOPIC_ID:
                continue
            try:
                await self._bot.delete_forum_topic(forum_chat_id, int(topic_id))
            except (TelegramBadRequest, TelegramForbiddenError) as error:
                log.warning(
                    self._tag,
                    "тему не удалил",
                    f"topic={topic_id}",
                    str(error),
                )
            except Exception as error:
                log.error(self._tag, "тему не удалил", f"topic={topic_id}", error)

    async def _titled(self, client: Client, chat: object) -> str:
        """Имя чата. Незнакомого собеседника сначала спрашивает у MAX.

        Args:
            client: Клиент с контактами.
            chat: Чат.

        Returns:
            Подпись темы.
        """
        await _remember_peers(client, chat)
        return _chat_title(client, chat)

    async def _send_content(
        self,
        chat_id: int,
        topic_id: int | None,
        message: MaxMessage,
        body: str,
        reply_to: int | None,
        silent: bool,
        quote: str | None = None,
    ) -> list[int]:
        """Отправляет текст и вложения по порядку.

        Args:
            chat_id: Куда.
            topic_id: Тема или None для лички.
            message: Исходное сообщение MAX.
            body: Текст.
            reply_to: На что ответить.
            silent: Без звука.
            quote: Цитата для первого куска, если ответ не примут.

        Returns:
            id сообщений Telegram.
        """
        files = _file_attaches(message)
        ids: list[int] = []
        caption_budget = body if len(body) <= TELEGRAM_CAPTION_LIMIT else ""
        leading = body if files and not caption_budget else ""
        if leading:
            ids.extend(await self._send_text(chat_id, topic_id, leading, reply_to, silent, quote))
            reply_to = None
            quote = None
        if not files:
            if body:
                ids.extend(await self._send_text(chat_id, topic_id, body, reply_to, silent, quote))
            return ids

        caption_used = False
        for attach in files:
            caption = caption_budget if caption_budget and not caption_used else None
            sent = await self._send_attach(
                chat_id,
                topic_id,
                message,
                attach,
                caption,
                reply_to if not ids else None,
                silent,
                quote if not ids else None,
            )
            reply_to = None
            quote = None
            if sent is not None:
                ids.append(sent)
                if caption:
                    caption_used = True
        if body and not caption_used and not leading:
            ids.extend(await self._send_text(chat_id, topic_id, body, reply_to, silent, quote))
        return ids

    async def _send_text(
        self,
        chat_id: int,
        topic_id: int | None,
        text: str,
        reply_to: int | None,
        silent: bool,
        quote: str | None = None,
    ) -> list[int]:
        """Шлёт текст кусками по лимиту Telegram.

        Args:
            chat_id: Чат.
            topic_id: Тема или None.
            text: Текст.
            reply_to: Ответ только у первого куска.
            silent: Без звука.
            quote: Цитата, если первый ответ Telegram не примет.

        Returns:
            id сообщений.
        """
        ids: list[int] = []
        for index, chunk in enumerate(split_text(text, TELEGRAM_TEXT_LIMIT)):
            reply = reply_to if index == 0 else None
            piece_quote = quote if index == 0 else None
            sent = await self._deliver_payload(
                lambda reply_id, body, chat_id=chat_id, topic_id=topic_id, silent=silent: (
                    self._bot.send_message(
                        **_target(chat_id, topic_id, reply_id, silent, text=body or "")
                    )
                ),
                reply,
                chunk,
                piece_quote,
            )
            ids.append(sent.message_id)
        return ids

    async def _deliver_payload(
        self,
        sender,
        reply_to: int | None,
        text: str | None,
        quote: str | None,
    ):
        """Отправляет кусок. Если оригинал в Telegram не найден, повторяет с цитатой.

        Args:
            sender: Функция (reply_to, text), которая возвращает корутину Bot API.
            reply_to: Сообщение Telegram или None.
            text: Текст или подпись.
            quote: Короткая цитата. В лог текст переписки не пишется.

        Returns:
            Ответ Bot API.
        """
        try:
            return await self._call(lambda: sender(reply_to, text))
        except TelegramBadRequest as error:
            if reply_to is None or not _reply_rejected(error):
                raise
            log.warning(
                self._tag,
                "Telegram не принял ответ, шлю с цитатой",
                f"reply={reply_to}",
            )
            fallback = _prepend_quote(text, quote) if quote else text
            return await self._call(lambda: sender(None, fallback))

    async def _send_attach(
        self,
        chat_id: int,
        topic_id: int | None,
        message: MaxMessage,
        attach: object,
        caption: str | None,
        reply_to: int | None,
        silent: bool,
        quote: str | None = None,
    ) -> int | None:
        """Скачивает одно вложение и отправляет его в Telegram.

        Args:
            chat_id: Чат.
            topic_id: Тема или None.
            message: Сообщение, нужно для get_file_by_id.
            attach: Вложение PyMax.
            caption: Подпись или None.
            reply_to: Ответ.
            silent: Без звука.
            quote: Цитата, если ответ Telegram не примет.

        Returns:
            id сообщения или None, если файл не скачался.
        """
        path: Path | None = None
        try:
            kind, path = await self._download_attach(message, attach)
            if path is None or kind is None:
                note = "Вложение из MAX не скачалось."
                sent = await self._send_text(chat_id, topic_id, note, reply_to, silent, quote)
                return sent[0] if sent else None
            file = FSInputFile(path)

            def post(reply_id: int | None, body: str | None):
                target = _target(chat_id, topic_id, reply_id, silent, caption=body)
                if kind == "photo":
                    return self._bot.send_photo(photo=file, **target)
                if kind == "video":
                    return self._bot.send_video(video=file, **target)
                if kind == "voice":
                    return self._bot.send_voice(voice=file, **target)
                if kind == "audio":
                    return self._bot.send_audio(audio=file, **target)
                return self._bot.send_document(document=file, **target)

            sent = await self._deliver_payload(post, reply_to, caption, quote)
            return sent.message_id
        except MediaTooLargeError:
            sent = await self._send_text(
                chat_id,
                topic_id,
                "Файл из MAX больше 48 МБ, бот его не перешлёт.",
                reply_to,
                silent,
                quote,
            )
            return sent[0] if sent else None
        except (MediaDownloadError, TelegramBadRequest) as error:
            log.warning(self._tag, "вложение не дошло", error)
            return None
        finally:
            if path is not None:
                self._cache.remove(path)

    async def _download_attach(
        self,
        message: MaxMessage,
        attach: object,
    ) -> tuple[str | None, Path | None]:
        """Достаёт файл вложения на диск.

        Args:
            message: Сообщение с chat_id и id.
            attach: Вложение.

        Returns:
            Пара: вид для Telegram (photo, video, voice, audio, document) и путь.
        """
        if isinstance(attach, PhotoAttachment) and attach.base_url:
            path = self._cache.allocate(".jpg")
            await download_url(attach.base_url, path, MEDIA_SIZE_LIMIT_BYTES)
            return "photo", path
        if isinstance(attach, VideoAttachment) and message.chat_id is not None:
            info = await _video_url(message, attach)
            if info:
                path = self._cache.allocate(".mp4")
                await download_url(info, path, MEDIA_SIZE_LIMIT_BYTES)
                return "video", path
        if isinstance(attach, FileAttachment) and message.chat_id is not None:
            info = await _file_url(message, attach)
            if info:
                suffix = Path(attach.name).suffix or ".bin"
                path = self._cache.allocate(suffix)
                await download_url(info, path, MEDIA_SIZE_LIMIT_BYTES)
                return "document", path
        if isinstance(attach, AudioAttachment):
            if plan_voice_receive(attach.url) == VoiceReceivePlan.TEXT_ONLY:
                log.warning(
                    self._tag,
                    "voice without url",
                    f"audio_id={attach.audio_id}",
                    f"token_set={bool(attach.token)}",
                )
                return None, None
            path = self._cache.allocate(".ogg")
            await download_url(attach.url or "", path, MEDIA_SIZE_LIMIT_BYTES)
            if looks_like_ogg(read_prefix(path)):
                return "voice", path
            return "audio", path
        if isinstance(attach, StickerAttachment) and attach.url:
            suffix = Path(attach.url.split("?")[0]).suffix or ".webp"
            path = self._cache.allocate(suffix)
            await download_url(attach.url, path, MEDIA_SIZE_LIMIT_BYTES)
            if suffix.lower() in {".webp", ".png", ".jpg", ".jpeg"}:
                return "photo", path
            return "document", path
        return None, None

    async def _telegram_attachment(
        self,
        message: TelegramMessage,
    ) -> tuple[object | None, Path | None]:
        """Готовит вложение PyMax из сообщения Telegram.

        Args:
            message: Сообщение из темы.

        Returns:
            Объект Photo/File/Video/Voice/VideoNote и путь, который надо удалить.
            Оба None, если вложения нет.
        """
        if message.photo:
            return await self._as_photo(message.photo[-1].file_id, "photo.jpg")
        if message.voice:
            return await self._as_voice(
                message.voice.file_id,
                "voice.ogg",
                message.voice.duration,
                message.voice.mime_type,
            )
        if message.video_note:
            path = await self._download_telegram(message.video_note.file_id, ".mp4")
            duration = max(message.video_note.duration, 1) * 1000
            return VideoNote(path=str(path), name="video.mp4", duration=duration), path
        if message.video:
            path = await self._download_telegram(message.video.file_id, ".mp4")
            return Video(path=str(path), name="video.mp4"), path
        if message.animation:
            path = await self._download_telegram(message.animation.file_id, ".mp4")
            return Video(path=str(path), name="animation.mp4"), path
        if message.audio:
            name = message.audio.file_name or "audio.mp3"
            if telegram_voice_is_ogg(message.audio.mime_type, name):
                return await self._as_voice(
                    message.audio.file_id,
                    name,
                    message.audio.duration or 1,
                    message.audio.mime_type,
                )
            path = await self._download_telegram(message.audio.file_id, Path(name).suffix or ".mp3")
            return File(path=str(path), name=_safe_name(name, "audio")), path
        if message.sticker:
            if message.sticker.is_video:
                name = "sticker.webm"
            elif message.sticker.is_animated:
                name = "sticker.tgs"
            else:
                name = "sticker.webp"
            suffix = Path(name).suffix
            path = await self._download_telegram(message.sticker.file_id, suffix)
            if name.endswith(".webp"):
                return Photo(path=str(path), name=name), path
            return File(path=str(path), name=name), path
        if message.document:
            name = _safe_name(message.document.file_name or "file.bin", "file.bin")
            suffix = Path(name).suffix or ".bin"
            if telegram_voice_is_ogg(message.document.mime_type, name):
                return await self._as_voice(
                    message.document.file_id,
                    name,
                    1,
                    message.document.mime_type,
                )
            path = await self._download_telegram(message.document.file_id, suffix)
            if suffix.lower() in {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}:
                return Photo(path=str(path), name=name), path
            if suffix.lower() in {".mp4", ".mov", ".mkv"}:
                return Video(path=str(path), name=name), path
            return File(path=str(path), name=name), path
        return None, None

    async def _as_photo(self, file_id: str, name: str) -> tuple[Photo, Path]:
        """Скачивает картинку Telegram и заворачивает её в Photo.

        Args:
            file_id: file_id Telegram.
            name: Имя с разрешённым расширением.

        Returns:
            Photo и путь.
        """
        path = await self._download_telegram(file_id, Path(name).suffix or ".jpg")
        return Photo(path=str(path), name=name), path

    async def _as_voice(
        self,
        file_id: str,
        name: str,
        duration_seconds: int,
        mime_type: str | None,
    ) -> tuple[Voice, Path]:
        """Скачивает OGG и заворачивает его в Voice.

        Args:
            file_id: file_id Telegram.
            name: Имя файла.
            duration_seconds: Длительность из Telegram, в секундах.
            mime_type: MIME. Не OGG сюда попадать не должен.

        Returns:
            Voice и путь.
        """
        if not telegram_voice_is_ogg(mime_type, name):
            raise MediaDownloadError("voice is not ogg")
        path = await self._download_telegram(file_id, ".ogg")
        duration = max(duration_seconds, 1) * 1000
        return Voice(path=str(path), name=_safe_name(name, "voice.ogg"), duration=duration), path

    async def _download_telegram(self, file_id: str, suffix: str) -> Path:
        """Скачивает файл бота во временный каталог.

        Args:
            file_id: file_id Telegram.
            suffix: Расширение.

        Returns:
            Путь.

        Raises:
            MediaTooLargeError: Файл больше лимита.
        """
        telegram_file = await self._bot.get_file(file_id)
        if telegram_file.file_size and telegram_file.file_size > MEDIA_SIZE_LIMIT_BYTES:
            raise MediaTooLargeError()
        if not telegram_file.file_path:
            raise MediaDownloadError("telegram file has no path")
        path = self._cache.allocate(suffix)
        try:
            await self._bot.download_file(telegram_file.file_path, destination=path)
        except Exception:
            self._cache.remove(path)
            raise
        return path

    async def _reply_target(
        self,
        chat_row_id: int,
        message: MaxMessage,
        telegram_chat_id: int,
    ) -> int | None:
        """Ищет Telegram-сообщение в этом чате, на которое MAX ответил.

        Свои сообщения из темы и из Mini App тоже находятся: пара id пишется
        и для исходящих, и для эха, которое легло в тему.

        Args:
            chat_row_id: max_chat.id.
            message: Сообщение с link.
            telegram_chat_id: Форум или личка, куда сейчас пишем.

        Returns:
            telegram message id или None.
        """
        link = message.link
        if not _is_reply_link(link):
            return None
        message_id = _linked_message_id(link)
        if message_id is None:
            return None
        finder = getattr(self._repository, "find_telegram_message_id", None)
        if finder is None:
            ids = await self._repository.list_telegram_message_ids(chat_row_id, message_id)
            return ids[0] if ids else None
        found = await finder(chat_row_id, message_id, telegram_chat_id)
        return int(found) if found is not None else None

    async def _max_reply_target(self, message: TelegramMessage) -> int | None:
        """Ищет сообщение MAX, на которое ответили в теме.

        Служебный ответ на шапку темы не считается ответом на сообщение MAX.

        Args:
            message: Сообщение Telegram.

        Returns:
            id MAX или None.
        """
        replied = message.reply_to_message
        if replied is None:
            return None
        thread_id = message.message_thread_id
        if thread_id is not None and replied.message_id == thread_id:
            return None
        link = await self._repository.find_link_by_telegram(message.chat.id, replied.message_id)
        if link is None:
            return None
        return int(link.max_message_id)

    async def _owner(self, account_id: int) -> TelegramUser | None:
        """Владелец аккаунта MAX.

        Args:
            account_id: max_account.id.

        Returns:
            Пользователь или None.
        """
        account = await self._repository.get_max_account(account_id)
        if account is None:
            return None
        return await self._repository.get_user_by_id(account.user_id)

    async def _load_history(self, client: Client, chat_id: int, last_sync: int) -> list[MaxMessage]:
        """Листает историю, пока страница не дойдёт до курсора.

        Args:
            client: Клиент MAX.
            chat_id: Чат.
            last_sync: Уже виденный id.

        Returns:
            Сообщения без гарантии порядка. Порядок наводит select_missed_messages.
        """
        collected: list[MaxMessage] = []
        seen: set[int] = set()
        from_time: int | None = None
        while True:
            batch = await client.fetch_history(
                chat_id,
                backward=HISTORY_PAGE_SIZE,
                from_time=from_time,
            )
            _bind_history_chat(batch, chat_id)
            fresh = [item for item in batch if item.id not in seen]
            if not fresh:
                break
            for item in fresh:
                seen.add(item.id)
            collected.extend(fresh)
            if page_reached_cursor([item.id for item in batch], last_sync):
                break
            oldest = min(batch, key=lambda item: (item.time, item.id))
            next_from = next_history_from_time(oldest.time, from_time)
            if next_from is None:
                break
            from_time = next_from
        return collected

    async def _load_recent(self, client: Client, chat_id: int, limit: int) -> list[MaxMessage]:
        """Берёт одну страницу последних сообщений.

        Args:
            client: Клиент MAX.
            chat_id: Чат.
            limit: Сколько просить. Это потолок импорта, не догонки.

        Returns:
            Сообщения страницы, как их отдал MAX. У них проставлен chat_id
            запроса: в ответе истории его часто нет, а 0 — это «Избранное».
        """
        history = list(await client.fetch_history(chat_id, backward=limit) or [])
        _bind_history_chat(history, chat_id)
        log.info(
            self._tag,
            "история",
            f"chat={chat_id}",
            f"requested={limit}",
            f"returned={len(history)}",
        )
        return history

    async def _call(self, factory):
        """Повторяет вызов Telegram, пока flood limit не отпустит.

        Args:
            factory: Функция без аргументов, возвращающая корутину.

        Returns:
            Результат вызова.
        """
        while True:
            try:
                return await factory()
            except TelegramRetryAfter as error:
                log.warning(
                    self._tag,
                    "Telegram просит подождать",
                    f"retry_after={error.retry_after}",
                )
                await asyncio.sleep(error.retry_after + 0.5)


def _target(
    chat_id: int,
    topic_id: int | None,
    reply_to: int | None,
    silent: bool,
    text: str | None = None,
    caption: str | None = None,
) -> dict:
    """Собирает аргументы send_* без пустых полей.

    Args:
        chat_id: Чат.
        topic_id: Тема или None.
        reply_to: Ответ или None.
        silent: Без звука.
        text: Текст send_message.
        caption: Подпись медиа.

    Returns:
        Словарь для распаковки.
    """
    payload: dict = {"chat_id": chat_id, "disable_notification": silent}
    if topic_id is not None:
        payload["message_thread_id"] = topic_id
    if reply_to is not None:
        payload["reply_parameters"] = ReplyParameters(
            message_id=reply_to,
            allow_sending_without_reply=True,
        )
    if text is not None:
        payload["text"] = text
    if caption:
        payload["caption"] = caption
    return payload


def _max_int(value: object) -> int | None:
    """Целое id MAX. Строка и int — одно значение, в том числе длиннее 2^53.

    Args:
        value: id из кадра, ответа отправки или события.

    Returns:
        Точный int или None.
    """
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        text = value.strip()
        if text.isdigit() or (text.startswith("-") and text[1:].isdigit()):
            return int(text)
    return None


def _stick_int(message: object, field: str) -> int | None:
    """Кладёт int в поле сообщения, если там была десятичная строка.

    Args:
        message: Сообщение MAX.
        field: id, chat_id или sender.

    Returns:
        int или None, если поля нет или это не число.
    """
    number = _max_int(getattr(message, field, None))
    if number is None:
        return None
    if getattr(message, field, None) is not number:
        try:
            setattr(message, field, number)
        except Exception:
            return number
    return number


def _own_id(client: Client) -> int | None:
    """ID своего профиля MAX.

    Args:
        client: Клиент после входа.

    Returns:
        id или None, если профиля ещё нет.
    """
    if client.me is None or client.me.contact is None:
        return None
    return client.me.contact.id


def _log_import(
    chat: object,
    decision: str,
    reason: str,
    loaded: int,
    delivered: int,
    *,
    target: str,
    requested: int | None = None,
) -> None:
    """Пишет одну строку про решение по чату. Текст сообщений сюда не входит.

    Args:
        chat: Чат MAX.
        decision: import или skip.
        reason: Почему так.
        loaded: Сколько сообщений прочитали.
        delivered: Сколько легло в Telegram, а не просто закрылось без отправки.
        target: forum:<id>:thread=<id> или dm:<id>.
        requested: Сколько сообщений просили у истории. None, если не просили.
    """
    details = [
        f"chat={getattr(chat, 'id', None)}",
        f"type={_chat_type(chat) or '-'}",
        f"has_messages={chat_has_messages(chat)}",
        f"decision={decision}",
        f"reason={reason}",
        f"loaded={loaded}",
        f"delivered={delivered}",
        f"target={target}",
    ]
    if requested is not None:
        details.append(f"requested={requested}")
    log.info("Bridge", "чат импорта", *details)


def _placed_target(target: str) -> bool:
    """Сообщение реально ушло в Telegram, а не закрылось без отправки.

    Args:
        target: Подпись места или skip:причина.

    Returns:
        False для пропусков без темы и без лички.
    """
    return not target.startswith("skip:")


def _delivery_target(chat_id: int, topic_id: int | None, *, forum: bool) -> str:
    """Подпись места доставки для лога.

    Args:
        chat_id: Чат Telegram.
        topic_id: Тема форума. None в личке.
        forum: Это супергруппа, а не личка.

    Returns:
        forum:<id>:thread=<id> или dm:<id>.
    """
    if forum:
        thread = topic_id if topic_id is not None else "-"
        return f"forum:{chat_id}:thread={thread}"
    return f"dm:{chat_id}"


def _bind_history_chat(messages: list, chat_id: int) -> None:
    """Ставит чат запроса на сообщения истории, у которых MAX его не прислал.

    id 0 остаётся 0: это «Избранное», а не «чата нет».

    Args:
        messages: Страница истории.
        chat_id: Чат, который просили.
    """
    for message in messages:
        if getattr(message, "chat_id", None) is not None:
            continue
        try:
            message.chat_id = chat_id
        except Exception as error:
            log.error("Bridge", "не проставил chat_id истории", f"chat={chat_id}", error)


def _topic_unchanged(error: TelegramBadRequest) -> bool:
    """Telegram говорит, что имя темы уже такое. Это не сбой.

    Args:
        error: Ответ editForumTopic.

    Returns:
        True для TOPIC_NOT_MODIFIED.
    """
    return "topic_not_modified" in str(error).lower()


async def _stored_topic_titles(repository: object, account_id: int) -> dict[int, str]:
    """Имена чатов, которые уже лежат в базе. Нужны, чтобы не дёргать форум зря.

    Args:
        repository: Репозиторий. В тестах метода может не быть.
        account_id: max_account.id.

    Returns:
        max_chat_id → title.
    """
    getter = getattr(repository, "list_account_chats", None)
    if getter is None:
        return {}
    stored: dict[int, str] = {}
    for row in await getter(account_id) or []:
        try:
            stored[int(row.max_chat_id)] = str(row.title or "")
        except (TypeError, ValueError, AttributeError):
            continue
    return stored


def _topic_missing(error: TelegramBadRequest) -> bool:
    """Тема уже удалена, повторно создавать можно.

    Args:
        error: Ответ Telegram на editForumTopic.

    Returns:
        True, если такого message_thread_id в группе нет.
    """
    text = str(error).lower()
    return any(
        needle in text
        for needle in (
            "message thread not found",
            "thread not found",
            "topic_id_invalid",
            "topic_deleted",
            "topic not found",
        )
    )


async def _remember_peers(client: Client, chat: object) -> None:
    """Подгружает собеседника, которого нет в контактах login.

    Служебный аккаунт «Безопасность» так и находится: в списке чатов у диалога
    есть его id, а имени в contacts нет.

    Args:
        client: Клиент MAX.
        chat: Чат.
    """
    if chat is None or _chat_type(chat) != "DIALOG":
        return
    getter = getattr(client, "get_users", None)
    if getter is None:
        return
    me = _own_id(client)
    known = {user.id for user in (client.contacts or []) if user is not None}
    missing = [peer for peer in _participant_ids(chat) if peer not in known and peer != me]
    if not missing:
        return
    try:
        users = await getter(missing)
    except Exception as error:
        log.error("Bridge", "не прочитал собеседника", f"chat={getattr(chat, 'id', None)}", error)
        return
    contacts = client.contacts
    if contacts is None:
        return
    for user in users or []:
        if user is None or user.id in known:
            continue
        try:
            contacts.append(user)
        except AttributeError as error:
            log.error("Bridge", "список контактов не дополняется", error)
            return
        known.add(user.id)


def _bind_sent_chat(message: object, chat_id: int) -> None:
    """Дописывает id чата, если ответ opcode 64 пришёл без него.

    Args:
        message: Сообщение, которое вернул MAX.
        chat_id: Чат, куда ушла отправка.
    """
    if getattr(message, "chat_id", None) is not None:
        return
    try:
        message.chat_id = chat_id
    except Exception:
        return


def _find_chat(client: Client, chat_id: int):
    """Ищет чат в том, что MAX отдал при входе.

    Args:
        client: Клиент.
        chat_id: id чата.

    Returns:
        Chat или None.
    """
    for chat in client.chats or []:
        if chat.id == chat_id:
            return chat
    return None


def _chat_type(chat) -> str | None:
    """Строковый тип чата.

    Args:
        chat: Chat PyMax или None.

    Returns:
        DIALOG, CHAT, CHANNEL или None.
    """
    if chat is None:
        return None
    value = chat.type.value if hasattr(chat.type, "value") else str(chat.type)
    return value


def _chat_title(client: Client, chat) -> str:
    """Имя чата: своё название, имя собеседника, служебный MAX или номер.

    Args:
        client: Клиент с контактами.
        chat: Чат или None.

    Returns:
        Подпись.
    """
    if chat is None:
        return "Чат"
    fallback = None
    peer_options = None
    chat_type = _chat_type(chat)
    for user in _peers(client, chat):
        if peer_options is None:
            peer_options = getattr(user, "options", None)
        name = _person_name(user)
        if name and fallback is None:
            fallback = name
    me = _own_id(client)
    raw_participants = getattr(chat, "participants", None)
    other_count = None
    if raw_participants is not None:
        others = _participant_ids(chat)
        if me is not None:
            others.discard(me)
        other_count = len(others)
    service = is_max_service_chat(
        chat.id,
        chat_type,
        getattr(chat, "options", None),
        peer_options,
        other_participants=other_count,
        peer_name=fallback,
    )
    return resolve_chat_title(chat.title, fallback, chat.id, service=service)


def _peers(client: Client, chat) -> list:
    """Участники чата, кроме самого аккаунта.

    Args:
        client: Клиент с контактами.
        chat: Чат.

    Returns:
        Контакты, которые есть в participants.
    """
    me = _own_id(client)
    participants = _participant_ids(chat)
    found = []
    for user in client.contacts or []:
        if user is None or user.id == me or user.id not in participants:
            continue
        found.append(user)
    return found


def _participant_ids(chat) -> set[int]:
    """id участников. У PyMax это словарь id → время прочтения.

    Args:
        chat: Чат.

    Returns:
        Множество id.
    """
    raw = getattr(chat, "participants", None) or {}
    if isinstance(raw, dict):
        values = raw.keys()
    else:
        values = raw
    ids: set[int] = set()
    for item in values:
        try:
            ids.add(int(item))
        except (TypeError, ValueError):
            continue
    return ids


def _last_message_id(chat: object) -> int | None:
    """id последнего сообщения чата.

    Args:
        chat: Чат MAX.

    Returns:
        id или None, если сообщений нет.
    """
    last = getattr(chat, "last_message", None)
    if last is None:
        return None
    message_id = getattr(last, "id", None)
    return int(message_id) if message_id is not None else None


def _person_name(user) -> str | None:
    """Имя контакта MAX.

    Args:
        user: User PyMax.

    Returns:
        Имя или None.
    """
    for item in user.names:
        if item.name:
            return item.name
        parts = [part for part in (item.first_name, item.last_name) if part]
        if parts:
            return " ".join(parts)
    return None


def _is_reply_link(link: object) -> bool:
    """Это ответ MAX, а не пересылка и не пустая связь.

    Args:
        link: Поле message.link или None.

    Returns:
        True только для типа REPLY.
    """
    if link is None:
        return False
    raw = getattr(link, "type", None)
    if raw == LinkType.REPLY or raw == LinkType.REPLY.value:
        return True
    value = getattr(raw, "value", None)
    return value == LinkType.REPLY.value


def _linked_message_id(link: object) -> int | None:
    """id исходного сообщения внутри связи.

    Args:
        link: Связь с вложенным сообщением или с message_id.

    Returns:
        id или None.
    """
    nested = getattr(link, "message", None)
    raw = getattr(nested, "id", None)
    if raw is None:
        raw = getattr(link, "message_id", None)
    try:
        return int(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None


def _reply_quote_line(message: MaxMessage, client: Client) -> str | None:
    """Короткая строка «автор: фрагмент», если сообщение — ответ.

    Текст переписки дальше этой строки не логируется.

    Args:
        message: Сообщение MAX.
        client: Клиент, чтобы назвать отправителя.

    Returns:
        Одна строка или None, если это не ответ.
    """
    link = message.link
    if not _is_reply_link(link):
        return None
    nested = getattr(link, "message", None)
    author = _reply_author(link, nested, client)
    snippet = _reply_snippet(nested)
    if author and snippet:
        return f"↩ {author}: {snippet}"
    if snippet:
        return f"↩ {snippet}"
    if author:
        return f"↩ {author}"
    return "↩ сообщение"


def _reply_author(link: object, nested: object, client: Client) -> str:
    """Имя автора цитаты. Своё сообщение подписывается «Вы».

    Args:
        link: Связь. У пересылки здесь бывает имя чата, у ответа обычно нет.
        nested: Исходное сообщение или None.
        client: Клиент с контактами.

    Returns:
        Имя или пустая строка.
    """
    named = getattr(link, "chat_name", None)
    if isinstance(named, str) and named.strip():
        return named.strip()
    sender = getattr(nested, "sender", None)
    try:
        sender_id = int(sender) if sender is not None else None
    except (TypeError, ValueError):
        sender_id = None
    me = _own_id(client)
    if me is not None and sender_id == me:
        return "Вы"
    if sender_id is None:
        return ""
    for user in client.contacts or []:
        if user is not None and getattr(user, "id", None) == sender_id:
            name = _person_name(user)
            if name:
                return name
    return f"id {sender_id}"


def _reply_snippet(nested: object) -> str:
    """Фрагмент исходного сообщения: текст или вид вложения.

    Args:
        nested: Исходное сообщение или None.

    Returns:
        Короткая строка без переводов строк. Пустая, если взять нечего.
    """
    if nested is None:
        return ""
    text = " ".join(str(getattr(nested, "text", "") or "").split())
    if text:
        if len(text) > 80:
            return f"{text[:80]}…"
        return text
    for attach in getattr(nested, "attaches", None) or []:
        label = _short_attach(attach)
        if label:
            return label
    return ""


def _short_attach(attach: object) -> str | None:
    """Короткий вид вложения для цитаты.

    Args:
        attach: Вложение PyMax.

    Returns:
        Слово или None.
    """
    if isinstance(attach, PhotoAttachment):
        return "фото"
    if isinstance(attach, VideoAttachment):
        return "видео"
    if isinstance(attach, AudioAttachment):
        return "голосовое"
    if isinstance(attach, StickerAttachment):
        return "стикер"
    if isinstance(attach, FileAttachment):
        name = getattr(attach, "name", None)
        if isinstance(name, str) and name.strip():
            return name.strip()
        return "файл"
    note = _attach_note(attach)
    return note


def _prepend_quote(body: str | None, quote: str | None) -> str:
    """Ставит цитату первой строкой, не повторяя её.

    Args:
        body: Уже собранный текст.
        quote: Строка цитаты или None.

    Returns:
        Текст для Telegram.
    """
    text = body or ""
    if not quote:
        return text
    if text == quote or text.startswith(f"{quote}\n"):
        return text
    if not text:
        return quote
    return f"{quote}\n{text}"


def _reply_rejected(error: TelegramBadRequest) -> bool:
    """Telegram не нашёл сообщение, на которое мы ответили.

    В теме форума флаг allow_sending_without_reply не спасает: ответ
    в другую тему отклоняется, и сообщение надо послать ещё раз.

    Args:
        error: Ответ Bot API.

    Returns:
        True, если причина именно в reply.
    """
    text = str(error).lower()
    return any(
        needle in text
        for needle in (
            "message to be replied not found",
            "replied message not found",
            "reply message not found",
            "message_id_invalid",
        )
    )


def _read_by_owner(chat: object | None, message: object, me: int | None) -> bool:
    """Сообщение уже прочитано нашим аккаунтом на другом устройстве.

    Args:
        chat: Чат с отметками участников.
        message: Сообщение.
        me: Наш id.

    Returns:
        True, если наша отметка не старше сообщения.
    """
    if chat is None or me is None:
        return False
    raw = getattr(chat, "participants", None)
    if not isinstance(raw, dict):
        return False
    mark = raw.get(me)
    if mark is None:
        mark = raw.get(str(me))
    try:
        value = int(mark)
    except (TypeError, ValueError):
        return False
    if value > 10_000_000_000:
        try:
            moment = int(getattr(message, "time", 0) or 0)
        except (TypeError, ValueError):
            return False
        return value >= moment
    try:
        return value >= int(getattr(message, "id", 0))
    except (TypeError, ValueError):
        return False


def _notification_text(message: object, client: object, chat: object | None) -> str:
    """Короткая строка уведомления. Текст обрезается, файл не описывается целиком.

    Args:
        message: Сообщение MAX.
        client: Клиент, чтобы найти имя.
        chat: Чат. В группе в строку входит его название.

    Returns:
        Строка или пусто, если писать нечего.
    """
    preview = _notify_preview(message)
    if not preview:
        return ""
    author = _notify_author(message, client)
    chat_type = _chat_type(chat)
    if chat_type in {"CHAT", "CHANNEL"}:
        title = _chat_title(client, chat) if chat is not None else "Чат"
        return f"{title} · {author}: {preview}"
    return f"{author}: {preview}"


def _notify_preview(message: object) -> str:
    """Текст до 100 символов или метка вложения.

    Args:
        message: Сообщение.

    Returns:
        Фрагмент или пустая строка.
    """
    text = " ".join(str(getattr(message, "text", "") or "").split())
    if text:
        if len(text) > 100:
            return f"{text[:99]}…"
        return text
    for attach in getattr(message, "attaches", None) or []:
        label = _notify_media_label(attach)
        if label:
            return label
    return ""


def _notify_media_label(attach: object) -> str | None:
    """Метка вложения для уведомления.

    Args:
        attach: Вложение PyMax.

    Returns:
        Скобка или None.
    """
    if isinstance(attach, PhotoAttachment):
        return "[Фото]"
    if isinstance(attach, VideoAttachment):
        return "[Видео]"
    if isinstance(attach, StickerAttachment):
        return "[Стикер]"
    if isinstance(attach, AudioAttachment):
        return "[Голосовое]"
    if isinstance(attach, FileAttachment):
        return "[Файл]"
    if isinstance(attach, ContactAttachment):
        return "[Контакт]"
    if isinstance(attach, ShareAttachment):
        return "[Ссылка]"
    if isinstance(attach, PollAttachment):
        return "[Опрос]"
    if isinstance(attach, CallAttachment):
        return "[Звонок]"
    return None


def _notify_author(message: object, client: object) -> str:
    """Имя отправителя для уведомления.

    Args:
        message: Сообщение.
        client: Клиент с контактами.

    Returns:
        Имя или id.
    """
    sender = getattr(message, "sender", None)
    if sender is None:
        return "Сообщение"
    for user in getattr(client, "contacts", None) or []:
        if user is not None and getattr(user, "id", None) == sender:
            name = _person_name(user)
            if name:
                return name
    return f"id {sender}"


def _compose_body(
    message: MaxMessage,
    client: Client,
    chat_type: str | None,
    *,
    as_own: bool = False,
) -> str:
    """Текст для Telegram: префикс автора в группе и пометки о том, что не является файлом.

    Args:
        message: Сообщение MAX.
        client: Клиент, чтобы найти имя отправителя.
        chat_type: Тип чата.
        as_own: Своё сообщение из истории. Префикс «Вы:», а не имя.

    Returns:
        Текст, возможно пустой.
    """
    lines: list[str] = []
    if as_own:
        lines.append(OWN_HISTORY_PREFIX)
    elif chat_type in {"CHAT", "CHANNEL"} and message.sender is not None:
        name = None
        for user in client.contacts or []:
            if user is not None and user.id == message.sender:
                name = _person_name(user)
                break
        lines.append(f"{name or f'id {message.sender}'}:")
    if message.text:
        lines.append(message.text)
    for attach in message.attaches:
        note = _attach_note(attach)
        if note:
            lines.append(note)
    return "\n".join(lines).strip()


def _attach_note(attach: object) -> str | None:
    """Короткая пометка для вложения, которое не скачивается файлом.

    Args:
        attach: Вложение.

    Returns:
        Текст или None.
    """
    voice_without_file = (
        isinstance(attach, AudioAttachment)
        and plan_voice_receive(attach.url) == VoiceReceivePlan.TEXT_ONLY
    )
    if voice_without_file:
        return "Голосовое сообщение без файла: MAX не прислал ссылку на аудио."
    if isinstance(attach, CallAttachment):
        return "Звонок в MAX."
    if isinstance(attach, ContactAttachment):
        name = attach.name or " ".join(
            part for part in (attach.first_name, attach.last_name) if part
        )
        return f"Контакт: {name}".strip()
    if isinstance(attach, ShareAttachment):
        return attach.url or attach.title or "Ссылка."
    if isinstance(attach, PollAttachment):
        return "Опрос в MAX."
    return None


def _file_attaches(message: MaxMessage) -> list[object]:
    """Вложения, которые пробуем скачать.

    Args:
        message: Сообщение MAX.

    Returns:
        Фото, видео, файлы, голос со ссылкой и стикеры.
    """
    downloadable = (
        PhotoAttachment,
        VideoAttachment,
        FileAttachment,
        AudioAttachment,
        StickerAttachment,
    )
    result = []
    for attach in message.attaches:
        if (
            isinstance(attach, AudioAttachment)
            and plan_voice_receive(attach.url) == VoiceReceivePlan.TEXT_ONLY
        ):
            continue
        if isinstance(attach, downloadable):
            result.append(attach)
    return result


def _telegram_reply_quote(message: TelegramMessage) -> str:
    """Цитата сообщения темы, если MAX не примет reply.

    Args:
        message: Сообщение из темы. Берётся то, на которое ответили.

    Returns:
        Строка «↩ автор: фрагмент».
    """
    replied = getattr(message, "reply_to_message", None)
    if replied is None:
        return fallback_quote(None, None)
    user = getattr(replied, "from_user", None)
    author = ""
    if user is not None:
        author = getattr(user, "full_name", None) or getattr(user, "first_name", None) or ""
    text = (getattr(replied, "text", None) or getattr(replied, "caption", None) or "").strip()
    if not text:
        text = _telegram_kind(replied)
    return fallback_quote(author, text)


def _telegram_kind(message: object) -> str:
    """Вид вложения, если у сообщения темы нет текста.

    Args:
        message: Сообщение, на которое ответили.

    Returns:
        Короткое слово или пустая строка.
    """
    if (
        getattr(message, "voice", None)
        or getattr(message, "video_note", None)
        or getattr(message, "audio", None)
    ):
        return "голосовое"
    if getattr(message, "photo", None):
        return "фото"
    if getattr(message, "video", None) or getattr(message, "animation", None):
        return "видео"
    sticker = getattr(message, "sticker", None)
    if sticker is not None:
        return getattr(sticker, "emoji", None) or "стикер"
    document = getattr(message, "document", None)
    if document is not None:
        return getattr(document, "file_name", None) or "файл"
    if getattr(message, "contact", None):
        return "контакт"
    return ""


def _telegram_text(message: TelegramMessage) -> str | None:
    """Текст или подпись. У стикера без подписи остаётся эмодзи.

    Args:
        message: Сообщение Telegram.

    Returns:
        Текст или None.
    """
    text = (message.text or message.caption or "").strip()
    if text:
        return text
    if message.sticker and message.sticker.emoji:
        return message.sticker.emoji
    if message.contact:
        name = " ".join(
            part for part in (message.contact.first_name, message.contact.last_name) if part
        )
        phone = message.contact.phone_number or ""
        combined = f"{name} {phone}".strip()
        return combined or None
    return None


def _safe_name(name: str, fallback: str) -> str:
    """Убирает путь из имени файла.

    Args:
        name: Как файл назван в Telegram.
        fallback: Если после чистки ничего не осталось.

    Returns:
        Имя без каталогов.
    """
    cleaned = Path(name).name.replace("\x00", "").strip()
    return cleaned or fallback


async def _video_url(message: MaxMessage, attach: VideoAttachment) -> str | None:
    """Просит у MAX временную ссылку на видео.

    Args:
        message: Сообщение, привязанное к клиенту.
        attach: Видео-вложение.

    Returns:
        URL или None.
    """
    actions = getattr(message, "_actions", None)
    if actions is None or message.chat_id is None:
        return None
    try:
        info = await actions.get_video_by_id(message.chat_id, message.id, attach.video_id)
    except Exception as error:
        log.warning("Bridge", "не получил ссылку на видео", error)
        return None
    return info.url if info is not None else None


async def _file_url(message: MaxMessage, attach: FileAttachment) -> str | None:
    """Просит у MAX временную ссылку на файл.

    Args:
        message: Сообщение.
        attach: Файл.

    Returns:
        URL или None.
    """
    if message.chat_id is None:
        return None
    actions = getattr(message, "_actions", None)
    if actions is None:
        return None
    try:
        info = await actions.get_file_by_id(message.chat_id, message.id, attach.file_id)
    except Exception as error:
        log.warning("Bridge", "не получил ссылку на файл", error)
        return None
    return info.url if info is not None else None
