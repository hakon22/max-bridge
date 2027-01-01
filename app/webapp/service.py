"""Запросы Mini App к уже поднятому клиенту MAX.

История и файлы живут в MAX. Здесь только сборка ответа и короткая дисковая копия,
пока её отдают в Telegram.
"""

import asyncio
import time
from contextlib import suppress
from pathlib import Path

from pymax.files import File, Photo, Video, Voice

import app.webapp.pymax_compat  # noqa: F401
from app.catch_up import history_time_millis, next_history_from_time
from app.config import configured_ffmpeg_binary
from app.constants import (
    HISTORY_UI_PAGE_SIZE,
    MEDIA_SIZE_LIMIT_BYTES,
    PROFILE_REFRESH_INTERVAL_SECONDS,
)
from app.delivery.bridge import DialogFailure, _find_chat, _own_id, _person_name, _reply_snippet
from app.logging import log
from app.max_chats import load_account_chats
from app.max_runtime.max_resilience import (
    run_idempotent_max_read,
    wait_max_session_before_send,
)
from app.max_runtime.message_edit import message_has_attachments
from app.max_runtime.reply_wire import fallback_quote, send_message_keeping_text
from app.media_cache import MediaCache, read_prefix
from app.phone import normalize_phone
from app.titles import SAVED_CHAT_ID
from app.voice import looks_like_ogg
from app.webapp.auth import account_is_linked
from app.webapp.cache import cached_download, sniff_media_type
from app.webapp.media import (
    attachment_source,
    attachment_source_forward,
    avatar_source,
    client_fetch_scope,
    hydrate_forward_attachments,
    hydrate_forward_attachments_many,
)
from app.webapp.presence import (
    affected_dialogs,
    dialog_peer_id,
    fetch_contact_presence,
    presence_from_event,
    present_presence,
)
from app.webapp.present import (
    _message_time,
    _version,
    forward_sender_ids,
    json_id,
    present_chat,
    present_message,
    user_avatar_url,
)
from app.webapp.profiles import ProfileRefresher, replace_chat
from app.webapp.reactions import (
    allowed_reactions,
    hydrate_message_reactions,
    present_reaction_event,
    toggle_reaction,
)
from app.webapp.search import (
    SEARCH_AROUND_SIDE,
    SEARCH_QUERY_MAX,
    SEARCH_SCAN_PAGES,
    clamp_limit,
    index_row_from_max,
    index_row_from_presented,
    message_index_ids,
    snippet_of,
)
from app.webapp.sent import SentLog, as_int, touch_last_message
from app.webapp.typing import present_typing


class WebAppError(Exception):
    """Ошибка, которую маршрут превращает в HTTP-ответ."""

    def __init__(self, status: int, detail: str) -> None:
        """Запоминает код.

        Args:
            status: HTTP-код.
            detail: Короткая причина.
        """
        super().__init__(detail)
        self.status = status
        self.detail = detail


class MiniAppService:
    """Чаты, история, отправка и картинки одного человека."""

    def __init__(
        self,
        repository: object,
        manager: object,
        bridge: object,
        hub: object,
        cache: MediaCache,
    ) -> None:
        """Сохраняет зависимости. Клиент берётся у менеджера в момент запроса.

        Args:
            repository: Служебные строки, не переписка.
            manager: Уже запущенные клиенты MAX.
            bridge: Переименование темы форума.
            hub: Сокеты Mini App.
            cache: Временный каталог.
        """
        self._repository = repository
        self._manager = manager
        self._bridge = bridge
        self._hub = hub
        self._cache = cache
        self._profiles = ProfileRefresher(bridge, hub)
        self._sent = SentLog()
        self._search_scans: dict[tuple[int, int], dict] = {}
        self._search_scan_locks: dict[tuple[int, int], asyncio.Lock] = {}
        self._task: asyncio.Task | None = None
        self._tag = "MiniApp"
        attach = getattr(bridge, "attach_sent", None)
        if attach is not None:
            attach(self._on_bridge_sent)

    def start(self) -> None:
        """Запускает редкий обход имён, пока процесс жив."""
        if self._task is not None:
            return
        self._task = asyncio.create_task(self._loop(), name="webapp-profiles")

    async def stop(self) -> None:
        """Останавливает обход. Повторный вызов ничего не делает."""
        task = self._task
        self._task = None
        if task is None:
            return
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task

    async def chats(self, telegram_id: int, *, force: bool = False) -> dict:
        """Список чатов этого аккаунта MAX.

        Args:
            telegram_id: Кто открыл Mini App.
            force: Не верить TTL и спросить MAX ещё раз.

        Returns:
            Папки, профиль и чаты.
        """
        try:
            run = self._require(telegram_id)
        except WebAppError as error:
            if error.status != 409 or not await account_is_linked(self._repository, telegram_id):
                raise
            # Привязка сохраняется до импорта истории. За время запроса к БД импорт
            # мог закончиться, поэтому ещё раз проверяем готовность клиента.
            run = self._manager.ready_run(telegram_id)
            if run is None:
                pending = self._manager.pending_link(telegram_id)
                detail = "max_starting" if pending is not None else "max_unavailable"
                raise WebAppError(503, detail) from error
        async with run.lock:
            await self._refresh_locked(run, force=force)
            payload = await self._present_list(run)
        return payload

    async def contacts(self, telegram_id: int, query: str) -> dict:
        """Контакты MAX этого человека, с необязательным поиском по имени и номеру.

        Args:
            telegram_id: Кто открыл Mini App.
            query: Строка поиска.

        Returns:
            Не больше пятидесяти контактов.
        """
        run = self._require(telegram_id)
        needle = query.strip().lower()
        people = []
        async with run.lock:
            for user in getattr(run.client, "contacts", None) or []:
                row = _contact_row(user)
                if row is None:
                    continue
                if needle and needle not in row["name"].lower() and needle not in row["phone"]:
                    continue
                people.append(row)
        people.sort(key=lambda item: item["name"].lower())
        return {"contacts": people[:50]}

    async def start_chat(
        self,
        telegram_id: int,
        *,
        phone: str | None,
        user_id: int | None,
    ) -> dict:
        """Открывает диалог по номеру или по контакту из списка.

        Номер ищется так же, как команда /new. Регистрации аккаунта нет.

        Args:
            telegram_id: Кто открывает.
            phone: Номер или None.
            user_id: id контакта MAX или None.

        Returns:
            Строка чата, которую можно сразу открыть.

        Raises:
            WebAppError: Номер кривой, человека нет в MAX или клиент не ответил.
        """
        if not phone and user_id is None:
            raise WebAppError(400, "contact")
        run = self._require(telegram_id)
        forum = await self._forum_id(telegram_id)
        async with run.lock:
            opened = await _open_saved(self, run, forum, phone, user_id)
            await self._refresh_locked(run, force=False)
            payload = await self._present_list(run)
        chat_id = opened.chat_id
        if chat_id is None:
            if opened.failure == DialogFailure.NOT_IN_MAX:
                raise WebAppError(404, "not_in_max")
            raise WebAppError(502, "max_unavailable")
        for chat in payload["chats"]:
            if str(chat["id"]) == str(chat_id):
                return {"chat": chat}
        return {
            "chat": {
                "id": json_id(chat_id) or "0",
                "title": opened.title or "Диалог",
                "type": "DIALOG",
                "preview": "",
                "time": None,
                "unread": 0,
                "muted": False,
                "hasAvatar": False,
                "avatarVersion": "",
            }
        }

    async def messages(
        self,
        telegram_id: int,
        chat_id: int,
        before: int | None,
        around: int | None = None,
    ) -> dict:
        """Страница истории. before — миллисекунды, старше которых нужна следующая страница.

        Свои отправки этой сессии, которых ещё нет в ответе MAX, дописываются
        из журнала opcode 64. Признак «есть ещё» считается по странице MAX,
        без этих добавок.

        Args:
            telegram_id: Владелец.
            chat_id: Чат MAX.
            before: Точка from_time или None для хвоста.
            around: Id сообщения, вокруг которого нужна страница.

        Returns:
            Сообщения от старых к новым и признак, что выше ещё есть.
        """
        run = self._require(telegram_id)
        async with run.lock:
            if around is not None:
                history = await self._history_around(run.client, chat_id, around)
            else:
                point = None if before is None else next_history_from_time(before, before)
                history = await self._history(run.client, chat_id, point)
            chat = _find_chat(run.client, chat_id)
            client = run.client
            hydrate_scope = _hydrate_scope(run, client)
            account_id = getattr(run, "account_id", None)
            if isinstance(account_id, int) and around is None:
                self._sent.forget(account_id, chat_id, _history_ids(history))
                extra = self._sent.pending(
                    account_id,
                    chat_id,
                    before,
                    history,
                    page_size=HISTORY_UI_PAGE_SIZE,
                )
            else:
                extra = []
            if extra:
                log.info(
                    "Bridge",
                    "событие",
                    "decision=delivered",
                    "reason=sent_history",
                    "path=history",
                    f"chat={chat_id}",
                    f"added={len(extra)}",
                )
            merged = [*history, *extra]
            await self._ensure_forward_senders(client, merged)
        await hydrate_forward_attachments_many(client, merged, cache_scope=hydrate_scope)
        async with run.lock:
            await hydrate_message_reactions(client, chat_id, merged)
            items = []
            for message in merged:
                if getattr(message, "chat_id", None) is None:
                    try:
                        message.chat_id = chat_id
                    except Exception:
                        pass
                items.append(present_message(message, client, chat))
        items.sort(key=lambda item: (item["time"], int(item["id"])))
        await self._remember_presented(run, chat_id, items)
        return {"messages": items, "hasMore": len(history) >= HISTORY_UI_PAGE_SIZE}

    async def search_messages(
        self,
        telegram_id: int,
        query: str,
        *,
        chat_id: int | None = None,
        before_ms: int | None = None,
        before_id: int | None = None,
        limit: int | None = None,
    ) -> dict:
        """Ищет сохранённый текст только у аккаунта этого человека.

        Внутри чата один раз за сессию дочитывает историю MAX и кладёт её
        в индекс. Следующие запросы этого чата читают только базу.
        Глобальный поиск ходит только в уже записанное.

        Args:
            telegram_id: Кто открыл Mini App.
            query: Строка поиска.
            chat_id: Чат или None для всех чатов аккаунта.
            before_ms: Курсор времени.
            before_id: Курсор id.
            limit: Размер страницы.

        Returns:
            hits, total, hasMore.

        Raises:
            WebAppError: Пустой запрос или нет аккаунта.
        """
        cleaned = (query or "").strip()
        if not cleaned:
            raise WebAppError(400, "empty")
        if len(cleaned) > SEARCH_QUERY_MAX:
            raise WebAppError(400, "query_too_long")
        account_id = await self._account_id_for(telegram_id)
        if chat_id is not None:
            run = self._require(telegram_id)
            await self._scan_chat_history(run, chat_id)
        finder = getattr(self._repository, "search_stored_messages", None)
        if finder is None:
            return {"hits": [], "total": 0, "hasMore": False}
        page_size = clamp_limit(limit)
        rows, total = await finder(
            account_id,
            cleaned,
            chat_id=chat_id,
            before_ms=before_ms,
            before_id=before_id,
            limit=page_size + 1,
        )
        has_more = len(rows) > page_size
        rows = rows[:page_size]
        hits = await self._present_search_hits(telegram_id, account_id, rows, cleaned)
        return {"hits": hits, "total": total, "hasMore": has_more}

    async def dialog_presence(self, telegram_id: int, chat_id: int) -> dict:
        """Присутствие собеседника в личном диалоге (Opcode.CONTACT_PRESENCE / 35).

        Args:
            telegram_id: Владелец.
            chat_id: Чат MAX.

        Returns:
            online, seenMs, hidden для шапки.

        Raises:
            WebAppError: Не диалог или нет собеседника.
        """
        run = self._require(telegram_id)
        async with run.lock:
            peer = dialog_peer_id(run.client, chat_id)
            if peer is None:
                raise WebAppError(400, "not_dialog")
            found = await fetch_contact_presence(run.client, [peer])
            snapshot = found.get(peer)
            if snapshot is None:
                raise WebAppError(502, "presence_unavailable")
            return present_presence(chat_id, snapshot)

    async def reactions_catalog(self, telegram_id: int, chat_id: int) -> dict:
        """Разрешённые emoji для реакций в чате.

        Args:
            telegram_id: Владелец.
            chat_id: Чат MAX.

        Returns:
            Список emoji.
        """
        run = self._require(telegram_id)
        async with run.lock:
            items = await allowed_reactions(run.client, chat_id)
        return {"emoji": items}

    async def set_reaction(
        self,
        telegram_id: int,
        chat_id: int,
        message_id: int,
        emoji: str | None,
        *,
        current_mine: str | None = None,
    ) -> dict:
        """Ставит или снимает реакцию на сообщении.

        Args:
            telegram_id: Кто реагирует.
            chat_id: Чат.
            message_id: Сообщение.
            emoji: Emoji или None для снятия.
            current_mine: Уже известная своя реакция.

        Returns:
            reactions в том же виде, что в сообщении.

        Raises:
            WebAppError: Клиент не смог применить реакцию.
        """
        run = self._require(telegram_id)
        async with run.lock:
            body = await toggle_reaction(
                run.client,
                chat_id,
                message_id,
                emoji,
                current_mine=current_mine,
            )
        if body is None:
            raise WebAppError(502, "reaction_failed")
        await self._hub.publish(
            run.telegram_id,
            {
                "type": "reaction",
                "chatId": json_id(chat_id),
                "messageId": json_id(message_id),
                "reactions": body,
            },
        )
        return {"reactions": body}

    async def send(
        self,
        telegram_id: int,
        chat_id: int,
        text: str,
        reply_to: int | None,
        files: list,
        voice: object | None,
        voice_duration: int | None,
    ) -> dict:
        """Отправляет текст, файлы или голосовое в чат MAX.

        Когда MAX вернул сообщение, копия кладётся в тему форума тем же
        путём, что и своё из официального клиента. Сбой темы не отменяет ответ.

        Args:
            telegram_id: Кто пишет.
            chat_id: Куда.
            text: Текст, можно пустой, если есть файл.
            reply_to: id сообщения, на которое отвечают.
            files: Загрузки FastAPI.
            voice: Голосовое или None.
            voice_duration: Длительность в миллисекундах.

        Returns:
            Отправленное сообщение в том же виде, что и история.
        """
        cleaned = (text or "").strip()
        if len(cleaned) > 4000:
            raise WebAppError(400, "text_too_long")
        if not cleaned and not files and voice is None:
            raise WebAppError(400, "empty")
        run = self._require_send(telegram_id)
        paths: list[Path] = []
        try:
            attachments = await self._attachments(files, voice, voice_duration, paths)
            async with run.lock:
                try:
                    sent = await send_message_keeping_text(
                        run.client,
                        chat_id=chat_id,
                        text=cleaned or None,
                        reply_to=reply_to,
                        attachments=attachments or None,
                        quote_for=(
                            None
                            if reply_to is None
                            else lambda: self._fallback_quote(run.client, chat_id, reply_to)
                        ),
                    )
                except WebAppError:
                    raise
                except Exception as error:
                    log.error(self._tag, "сообщение не ушло в MAX", f"chat={chat_id}", error)
                    raise WebAppError(502, "send_failed") from error
                self._prepare_sent(run.client, sent, chat_id)
                await self._publish_own(run, sent)
                await self._keep_sent(run, sent, "webapp_own", "message")
            chat = _find_chat(run.client, chat_id)
            body = present_message(sent, run.client, chat)
            await self._remember_presented(run, chat_id, [body])
            return body
        finally:
            for path in paths:
                self._cache.remove(path)

    async def edit(
        self,
        telegram_id: int,
        chat_id: int,
        message_id: int,
        text: str,
    ) -> dict:
        """Правит своё текстовое сообщение без вложений. Обрыв после кадра не повторяется.

        Args:
            telegram_id: Кто правит.
            chat_id: Чат MAX.
            message_id: Сообщение.
            text: Новый текст.

        Returns:
            Сообщение в том же виде, что и история, с признаком правки.

        Raises:
            WebAppError: Пустой текст, чужое сообщение или MAX не принял правку.
        """
        cleaned = (text or "").strip()
        if len(cleaned) > 4000:
            raise WebAppError(400, "text_too_long")
        if not cleaned:
            raise WebAppError(400, "empty")
        run = self._require_send(telegram_id)
        async with run.lock:
            current = await self._own_writable(
                run.client,
                chat_id,
                message_id,
                "edit_failed",
            )
            if not str(getattr(current, "text", None) or "").strip():
                raise WebAppError(400, "edit_not_allowed")
            if message_has_attachments(current):
                raise WebAppError(400, "edit_not_allowed")
            if not await wait_max_session_before_send(run.client):
                raise WebAppError(502, "edit_failed")
            editor = getattr(run.client, "edit_message", None)
            if editor is None:
                raise WebAppError(502, "edit_failed")
            try:
                edited = await editor(chat_id, message_id, text=cleaned)
            except Exception as error:
                log.error(self._tag, "правка не ушла в MAX", f"chat={chat_id}", error)
                raise WebAppError(502, "edit_failed") from error
            if edited is None or getattr(edited, "id", None) is None:
                raise WebAppError(502, "edit_failed")
            self._prepare_sent(run.client, edited, chat_id)
            if getattr(edited, "chat_id", None) is None:
                try:
                    edited.chat_id = chat_id
                except Exception:
                    pass
            await self._publish_topic_edit(run, edited)
            await self._keep_sent(run, edited, "webapp_edit", "edit")
            chat = _find_chat(run.client, chat_id)
            body = present_message(edited, run.client, chat)
            body["edited"] = True
            await self._remember_presented(run, chat_id, [body])
            return body

    async def delete(
        self,
        telegram_id: int,
        chat_id: int,
        message_id: int,
        for_me: bool,
    ) -> dict:
        """Удаляет своё сообщение. ``for_me`` — только у себя, иначе у всех.

        Args:
            telegram_id: Кто удаляет.
            chat_id: Чат MAX.
            message_id: Сообщение.
            for_me: True — скрыть только у этого аккаунта.

        Returns:
            ok.

        Raises:
            WebAppError: Чужое сообщение или MAX не принял удаление.
        """
        run = self._require_send(telegram_id)
        async with run.lock:
            await self._own_writable(run.client, chat_id, message_id, "delete_failed")
            if not await wait_max_session_before_send(run.client):
                raise WebAppError(502, "delete_failed")
            remover = getattr(run.client, "delete_message", None)
            if remover is None:
                raise WebAppError(502, "delete_failed")
            try:
                await remover(chat_id, [message_id], for_me)
            except Exception as error:
                log.error(self._tag, "удаление не ушло в MAX", f"chat={chat_id}", error)
                raise WebAppError(502, "delete_failed") from error
            await self._publish_topic_delete(run, chat_id, message_id)
            await self._hub_delete(run, chat_id, message_id)
            await self._forget_messages(run, chat_id, [message_id])
            return {"ok": True}

    async def _own_writable(
        self,
        client: object,
        chat_id: int,
        message_id: int,
        failed: str,
    ) -> object:
        """Читает сообщение и проверяет, что его можно править или удалить.

        Args:
            client: Клиент MAX.
            chat_id: Чат.
            message_id: Сообщение.
            failed: Код, если чтение не удалось.

        Returns:
            Сообщение MAX.

        Raises:
            WebAppError: Нет сообщения или оно чужое.
        """
        getter = getattr(client, "get_message", None)
        current = None
        if getter is not None:
            try:
                current = await run_idempotent_max_read(
                    client,
                    lambda: getter(chat_id, message_id),
                )
            except Exception as error:
                log.warning(self._tag, "сообщение для правки не прочиталось", error)
                if chat_id != SAVED_CHAT_ID:
                    raise WebAppError(502, failed) from error
        elif chat_id != SAVED_CHAT_ID:
            raise WebAppError(502, failed)
        if current is None and chat_id == SAVED_CHAT_ID:
            current = await self._saved_message(client, message_id)
        if current is None:
            raise WebAppError(404, "missing")
        found_chat = as_int(getattr(current, "chat_id", None))
        me = _own_id(client)
        if found_chat is not None and found_chat != chat_id:
            saved_alias = chat_id == SAVED_CHAT_ID and me is not None and found_chat == me
            if not saved_alias:
                raise WebAppError(404, "missing")
        sender = as_int(getattr(current, "sender", None))
        if sender is None and chat_id == SAVED_CHAT_ID and me is not None:
            sender = me
        if me is None or sender != me:
            raise WebAppError(403, "not_own")
        if getattr(current, "chat_id", None) is None:
            try:
                current.chat_id = chat_id
            except Exception:
                pass
        return current

    async def _saved_message(self, client: object, message_id: int) -> object | None:
        """Ищет сообщение «Избранного», если MSG_GET с chat_id 0 его не отдал.

        Args:
            client: Клиент MAX.
            message_id: Сообщение.

        Returns:
            Сообщение или None.
        """
        fetch = getattr(client, "fetch_history", None)
        if fetch is None:
            return None
        try:
            page = await run_idempotent_max_read(
                client,
                lambda: fetch(
                    SAVED_CHAT_ID,
                    backward=HISTORY_UI_PAGE_SIZE,
                    from_time=None,
                ),
            )
        except Exception as error:
            log.warning(self._tag, "история Избранного для правки не прочиталась", error)
            return None
        for message in list(page or []):
            if as_int(getattr(message, "id", None)) == message_id:
                return message
        return None

    async def _publish_topic_edit(self, run: object, message: object) -> None:
        """Правит копию в теме. Сбой темы не отменяет уже принятую правку MAX.

        Args:
            run: Прогон.
            message: Новая версия из MAX.
        """
        bridge = self._bridge
        account_id = getattr(run, "account_id", None)
        publish = getattr(bridge, "forward_max_edit", None) if bridge is not None else None
        if publish is None or not isinstance(account_id, int):
            return
        try:
            await publish(account_id, run.client, message)
        except Exception as error:
            log.error(self._tag, "правка не дошла до темы", error)

    async def _publish_topic_delete(
        self,
        run: object,
        chat_id: int,
        message_id: int,
    ) -> None:
        """Удаляет копию в теме. Сбой темы не возвращает сообщение в MAX.

        Args:
            run: Прогон.
            chat_id: Чат MAX.
            message_id: Удалённое сообщение.
        """
        bridge = self._bridge
        account_id = getattr(run, "account_id", None)
        publish = getattr(bridge, "forward_max_delete", None) if bridge is not None else None
        if publish is None or not isinstance(account_id, int):
            return
        try:
            await publish(account_id, chat_id, [message_id])
        except Exception as error:
            log.error(self._tag, "удаление не дошло до темы", error)

    async def _hub_delete(self, run: object, chat_id: int, message_id: int) -> None:
        """Убирает сообщение из открытой ленты Mini App.

        Args:
            run: Прогон.
            chat_id: Чат MAX.
            message_id: Удалённое сообщение.
        """
        if self._hub is None:
            return
        telegram_id = getattr(run, "telegram_id", None)
        if not isinstance(telegram_id, int):
            return
        await self._hub.publish(
            telegram_id,
            {
                "type": "delete",
                "chatId": json_id(chat_id),
                "messageIds": [json_id(message_id) or str(message_id)],
            },
        )

    async def _publish_own(self, run: object, message: object) -> None:
        """Кладёт своё сообщение из Mini App в тему. Ошибка темы остаётся в логе.

        MAX не присылает opcode 128 той сессии, которая отправила сообщение,
        поэтому живой мост его не видит. Пара id пишется здесь же: позднее эхо,
        живая синхронизация и догон при старте не кладут копию второй раз.
        Сообщение из самой темы сюда не попадает.

        Args:
            run: Прогон с аккаунтом и клиентом.
            message: То, что вернул MAX.
        """
        bridge = self._bridge
        if bridge is None:
            return
        account_id = getattr(run, "account_id", None)
        if not isinstance(account_id, int):
            return
        publish = getattr(bridge, "forward_max_message", None)
        if publish is None:
            return
        try:
            await publish(account_id, run.client, message, origin="webapp")
        except Exception as error:
            log.error(self._tag, "своё сообщение не легло в тему", error)

    async def _on_bridge_sent(
        self,
        account_id: int,
        client: object,
        message: object,
        origin: str,
        kind: str,
    ) -> None:
        """Кладёт ответ opcode 64 из темы в журнал и в сокет Mini App.

        Вызывается из моста, часто уже под замком прогона. Замок здесь не берётся.

        Args:
            account_id: max_account.id.
            client: Клиент, который отправил сообщение.
            message: Ответ MAX.
            origin: topic_own или topic_edit.
            kind: message или edit.
        """
        self._prepare_sent(client, message, as_int(getattr(message, "chat_id", None)))
        self._sent.remember(account_id, message)
        touch_last_message(client, message)
        run = self._run_for(account_id)
        if run is None:
            self._log_feed(message, origin, False, detail="no_run")
            return
        await self._keep_sent(run, message, origin, kind, remembered=True)

    async def _keep_sent(
        self,
        run: object,
        message: object,
        origin: str,
        kind: str,
        *,
        remembered: bool = False,
    ) -> None:
        """Запоминает свою отправку и пушит её в открытый Mini App.

        Повторный сокет с тем же id фронт схлопывает. Тема форума отсюда не шлётся:
        для Mini App это делает ``_publish_own``, для темы сообщение уже лежит в Telegram.

        Args:
            run: Прогон с аккаунтом и клиентом.
            message: Сообщение MAX.
            origin: Имя пути для лога.
            kind: message или edit.
            remembered: Журнал уже обновлён вызывающим кодом.
        """
        account_id = getattr(run, "account_id", None)
        client = getattr(run, "client", None)
        if isinstance(account_id, int) and not remembered:
            self._prepare_sent(client, message, as_int(getattr(message, "chat_id", None)))
            self._sent.remember(account_id, message)
            if client is not None:
                touch_last_message(client, message)
        pushed = await self._push_message(run, client, message, kind)
        target = "socket" if pushed else "history"
        self._log_feed(message, origin, True, target=target)

    def _prepare_sent(self, client: object, message: object, chat_id: int | None) -> None:
        """Дописывает чат, отправителя и время, если ответ opcode 64 их не принёс.

        Args:
            client: Клиент, чтобы взять свой id.
            message: Сообщение MAX.
            chat_id: Чат отправки или None.
        """
        if chat_id is not None and getattr(message, "chat_id", None) is None:
            try:
                message.chat_id = chat_id
            except Exception:
                pass
        if getattr(message, "sender", None) is None and client is not None:
            me = _own_id(client)
            if me is not None:
                try:
                    message.sender = me
                except Exception:
                    pass
        if _message_time(message) <= 0:
            try:
                message.time = int(time.time() * 1000)
            except Exception:
                pass

    def _run_for(self, account_id: int) -> object | None:
        """Живой прогон аккаунта, если менеджер это умеет.

        Args:
            account_id: max_account.id.

        Returns:
            Прогон или None.
        """
        finder = getattr(self._manager, "run_for_account", None)
        if finder is None:
            return None
        return finder(account_id)

    def _live_reason(self, run: object, client: object, message: object) -> str:
        """Откуда живое сообщение: чужое, своё с другого устройства или эхо opcode 64.

        Args:
            run: Прогон.
            client: Клиент.
            message: Сообщение MAX.

        Returns:
            inbound, max_device или echo.
        """
        account_id = getattr(run, "account_id", None)
        chat_id = as_int(getattr(message, "chat_id", None))
        message_id = as_int(getattr(message, "id", None))
        if (
            isinstance(account_id, int)
            and chat_id is not None
            and message_id is not None
            and self._sent.contains(account_id, chat_id, message_id)
        ):
            return "echo"
        me = _own_id(client)
        sender = as_int(getattr(message, "sender", None))
        if me is not None and sender == me:
            return "max_device"
        return "inbound"

    def _log_feed(
        self,
        message: object,
        reason: str,
        pushed: bool,
        *,
        target: str | None = None,
        detail: str | None = None,
    ) -> None:
        """Пишет путь сообщения в Mini App. Текст переписки в строку не попадает.

        Args:
            message: Сообщение MAX.
            reason: Имя пути.
            pushed: Ушло ли событие в сокет.
            target: socket, history или своё имя.
            detail: Короткая причина, если сокета нет.
        """
        where = target if target is not None else ("socket" if pushed else "none")
        parts = [
            "decision=delivered" if pushed or where == "history" else "decision=skipped",
            f"reason={reason}",
            "path=miniapp",
            f"chat={getattr(message, 'chat_id', None)}",
            f"max_message={getattr(message, 'id', None)}",
            f"target={where}",
        ]
        if detail:
            parts.append(f"detail={detail}")
        log.info("Bridge", "событие", *parts)

    async def mark_read(self, telegram_id: int, chat_id: int, message_id: int) -> dict:
        """Ставит отметку прочтения, если клиент это умеет.

        Args:
            telegram_id: Кто прочитал.
            chat_id: Чат.
            message_id: До какого сообщения.

        Returns:
            Короткий ответ.
        """
        run = self._require(telegram_id)
        async with run.lock:
            reader = getattr(run.client, "read_message", None)
            if reader is None:
                return {"ok": False}
            try:
                await reader(message_id, chat_id)
            except Exception as error:
                log.warning(self._tag, "прочтение не поставилось", f"chat={chat_id}", error)
                return {"ok": False}
        return {"ok": True}

    async def open_avatar(self, telegram_id: int, kind: str, entity_id: int) -> Path | None:
        """Локальная копия аватара. Чужой клиент сюда не попадает.

        Args:
            telegram_id: Чей аккаунт.
            kind: chat или user.
            entity_id: id.

        Returns:
            Файл или None, если картинки нет.
        """
        if kind not in {"chat", "user"}:
            return None
        run = self._require(telegram_id)
        async with run.lock:
            url = avatar_source(run.client, kind, entity_id)
        if not url:
            return None
        return await cached_download(self._cache.directory, f"avatar:{kind}:{entity_id}:{url}", url)

    async def open_media(
        self,
        telegram_id: int,
        chat_id: int,
        message_id: int,
        index: int,
        role: str,
        *,
        forward_depth: int | None = None,
    ) -> Path | None:
        """Локальная копия вложения. Сообщение каждый раз берётся из MAX.

        Args:
            telegram_id: Владелец.
            chat_id: Чат.
            message_id: Сообщение.
            index: Номер вложения.
            role: file, poster или lottie.
            forward_depth: Уровень вложенной пересылки или None.

        Returns:
            Файл или None.
        """
        run = self._require(telegram_id)
        async with run.lock:
            message = await self._one_message(run.client, chat_id, message_id)
            if message is None:
                log.info(
                    "Media",
                    "прокси не разрешилось",
                    "reason=no_message",
                    f"chat={chat_id}",
                    f"message={message_id}",
                    f"index={index}",
                    f"forward={forward_depth}",
                )
                return None
            if getattr(message, "chat_id", None) is None:
                try:
                    message.chat_id = chat_id
                except Exception:
                    pass
            hydrate_scope = _hydrate_scope(run, run.client)
            if forward_depth is not None:
                url = await attachment_source_forward(
                    run.client,
                    message,
                    forward_depth,
                    index,
                    role,
                    cache_scope=hydrate_scope,
                )
            else:
                url = await attachment_source(run.client, message, index, role)
                if url is None:
                    url = await attachment_source_forward(
                        run.client,
                        message,
                        0,
                        index,
                        role,
                        cache_scope=hydrate_scope,
                    )
        if not url:
            log.info(
                "Media",
                "прокси не разрешилось",
                "reason=no_url",
                f"chat={chat_id}",
                f"message={message_id}",
                f"index={index}",
                f"role={role}",
                f"forward={forward_depth}",
            )
            return None
        forward_tag = f":f{forward_depth}" if forward_depth is not None else ""
        return await cached_download(
            self._cache.directory,
            f"media:{chat_id}:{message_id}:{index}:{role}{forward_tag}:{url}",
            url,
            lottie=role == "lottie",
        )

    async def prepare_live_message(self, run: object, client: object, message: object) -> None:
        """Гидратация пересылок для live-события (вызывается под run.lock).

        Args:
            run: Прогон.
            client: Клиент MAX.
            message: Событие ленты.
        """
        if client is None:
            return
        await self._ensure_forward_senders(client, [message])
        try:
            await hydrate_forward_attachments(
                client,
                message,
                cache_scope=_hydrate_scope(run, client),
            )
        except Exception as error:
            log.warning(self._tag, "гидратация пересылки в сокете пропущена", error)

    async def on_message(self, run: object, client: object, message: object) -> None:
        """Новое сообщение в сокет. Вызывается уже под замком прогона.

        Своё с другого устройства MAX приходит opcode 128: эта сессия его
        не отправляла, поэтому журнал opcode 64 его не знает.

        Args:
            run: Прогон.
            client: Клиент.
            message: Сообщение MAX.
        """
        touch_last_message(client, message)
        pushed = await self._push_message(run, client, message, "message")
        await self._remember_max(run, message)
        self._log_feed(message, self._live_reason(run, client, message), pushed)

    async def on_edit(self, run: object, client: object, message: object) -> None:
        """Правка сообщения.

        Args:
            run: Прогон.
            client: Клиент.
            message: Новый текст.
        """
        touch_last_message(client, message)
        pushed = await self._push_message(run, client, message, "edit")
        await self._remember_max(run, message, drop_empty=True)
        self._log_feed(message, "edit", pushed)

    async def on_delete(self, run: object, event: object) -> None:
        """Удаление.

        Args:
            run: Прогон.
            event: Событие PyMax с chat_id и message_ids.
        """
        ids = []
        for item in getattr(event, "message_ids", None) or []:
            text = json_id(item)
            if text is not None:
                ids.append(text)
        await self._hub.publish(
            run.telegram_id,
            {
                "type": "delete",
                "chatId": json_id(getattr(event, "chat_id", None)),
                "messageIds": ids,
            },
        )
        chat_id = as_int(getattr(event, "chat_id", None))
        numbers = [as_int(item) for item in ids]
        await self._forget_messages(
            run,
            chat_id,
            [item for item in numbers if item is not None],
        )

    async def on_read(self, run: object, event: object) -> None:
        """Чужая или своя отметка прочтения.

        Args:
            run: Прогон.
            event: MessageReadEvent.
        """
        await self._hub.publish(
            run.telegram_id,
            {
                "type": "read",
                "chatId": json_id(getattr(event, "chat_id", None)),
                "userId": json_id(getattr(event, "user_id", None)),
                "mark": _safe_int(getattr(event, "mark", None)),
                "unread": bool(getattr(event, "set_as_unread", False)),
            },
        )

    async def on_reaction_update(self, run: object, event: object) -> None:
        """NOTIF_MSG_REACTIONS_CHANGED / YOU_REACTED: счётчики под сообщением.

        Args:
            run: Прогон.
            event: ReactionUpdateEvent.
        """
        if self._hub is None:
            return
        await self._hub.publish(
            run.telegram_id,
            {"type": "reaction", **present_reaction_event(event)},
        )

    async def on_chat(self, run: object, client: object, chat: object) -> None:
        """NOTIF_CHAT: имя группы или иконка.

        Args:
            run: Прогон.
            client: Клиент.
            chat: Обновлённый чат.
        """
        replace_chat(client, chat)
        await self._profiles.note_chats(run, self._repository, [chat])

    async def on_raw(self, run: object, client: object, frame: object) -> None:
        """Сырой кадр. Интересны только контакт и профиль.

        Args:
            run: Прогон.
            client: Клиент. Аргумент оставлен, кадр читает сам refresher с run.client.
            frame: Кадр PyMax.
        """
        del client
        await self._profiles.ingest_frame(run, frame, self._repository)

    async def on_presence(self, run: object, event: object) -> None:
        """NOTIF_PRESENCE (132): онлайн или last seen собеседника.

        Args:
            run: Прогон.
            event: PresenceEvent PyMax.
        """
        snapshot = presence_from_event(event)
        if snapshot is None:
            return
        client = getattr(run, "client", None)
        if client is None:
            return
        for chat in affected_dialogs(client, {snapshot.user_id}):
            chat_id = getattr(chat, "id", None)
            if chat_id is None:
                continue
            await self._hub.publish(
                run.telegram_id,
                {"type": "presence", **present_presence(int(chat_id), snapshot)},
            )

    async def on_typing(self, run: object, event: object) -> None:
        """NOTIF_TYPING: собеседник набирает текст. Уходит только владельцу аккаунта.

        Args:
            run: Прогон.
            event: TypingEvent PyMax.
        """
        client = getattr(run, "client", None)
        if client is None or self._hub is None:
            return
        payload = present_typing(event, client)
        if payload is None:
            return
        await self._hub.publish(run.telegram_id, payload)

    async def _loop(self) -> None:
        """Раз в несколько минут проходит по живым аккаунтам."""
        try:
            while True:
                await asyncio.sleep(PROFILE_REFRESH_INTERVAL_SECONDS)
                for run in self._manager.alive_runs():
                    try:
                        async with run.lock:
                            await self._refresh_locked(run, force=False)
                    except Exception as error:
                        log.error(self._tag, "профиль не обновился", error)
                    trim = getattr(self._repository, "trim_search_messages", None)
                    account_id = getattr(run, "account_id", None)
                    if trim is not None and isinstance(account_id, int):
                        try:
                            await trim(account_id)
                        except Exception as error:
                            log.warning(self._tag, "индекс поиска не обрезался", error)
        except asyncio.CancelledError:
            return

    async def _refresh_locked(self, run: object, *, force: bool) -> None:
        """Долистывает чаты и контакты, если снимок протух.

        Args:
            run: Прогон. Замок уже взят.
            force: Спросить даже свежий снимок.
        """
        if not force and self._profiles.fresh(run.account_id):
            return
        try:
            await load_account_chats(run.client)
        except Exception as error:
            log.error(self._tag, "список чатов не обновился", error)
        await self._profiles.sync(run, self._repository, force=True)

    async def _present_list(self, run: object) -> dict:
        """Собирает JSON списка из того, что уже лежит на клиенте.

        Args:
            run: Прогон.

        Returns:
            me, folders, chats.
        """
        rows = {}
        getter = getattr(self._repository, "list_account_chats", None)
        if getter is not None:
            for row in await getter(run.account_id) or []:
                try:
                    rows[int(row.max_chat_id)] = row
                except (TypeError, ValueError, AttributeError):
                    continue
        chats = []
        for chat in getattr(run.client, "chats", None) or []:
            if getattr(chat, "id", None) is None:
                continue
            row = rows.get(int(chat.id))
            muted = bool(getattr(row, "notifications_muted", False)) if row is not None else False
            chats.append(present_chat(run.client, chat, muted=muted))
        chats.sort(key=lambda item: item["time"] or 0, reverse=True)
        me = _own_id(run.client)
        contact = getattr(getattr(run.client, "me", None), "contact", None)
        from app.delivery.bridge import _person_name

        return {
            "me": {
                "id": json_id(me) or "0",
                "name": _person_name(contact) if contact is not None else "",
            },
            "folders": await _folders(run.client),
            "chats": chats,
        }

    async def _forum_id(self, telegram_id: int) -> int | None:
        """Супергруппа этого человека, если он её уже привязал.

        Args:
            telegram_id: Telegram ID.

        Returns:
            id группы или None.
        """
        getter = getattr(self._repository, "get_user_by_telegram_id", None)
        if getter is None:
            return None
        user = await getter(telegram_id)
        forum = getattr(user, "forum_chat_id", None) if user is not None else None
        return int(forum) if forum is not None else None

    async def _account_id_for(self, telegram_id: int) -> int:
        """max_account.id этого человека. Чужой аккаунт отсюда не берётся.

        Args:
            telegram_id: Telegram ID из подписи Mini App.

        Returns:
            id аккаунта MAX.

        Raises:
            WebAppError: Привязки нет.
        """
        user_getter = getattr(self._repository, "get_user_by_telegram_id", None)
        account_getter = getattr(self._repository, "get_max_account_by_user_id", None)
        if user_getter is None or account_getter is None:
            raise WebAppError(409, "max_not_linked")
        user = await user_getter(telegram_id)
        if user is None:
            raise WebAppError(409, "max_not_linked")
        account = await account_getter(user.id)
        if account is None:
            raise WebAppError(409, "max_not_linked")
        return int(account.id)

    async def _remember_presented(self, run: object, chat_id: int, items: list[dict]) -> None:
        """Пишет уже собранные сообщения ленты в индекс поиска.

        Args:
            run: Прогон с account_id.
            chat_id: Чат MAX.
            items: JSON сообщений.
        """
        account_id = getattr(run, "account_id", None)
        writer = getattr(self._repository, "remember_search_messages", None)
        if not isinstance(account_id, int) or writer is None:
            return
        rows = []
        for item in items:
            row = index_row_from_presented(item, chat_id)
            if row is not None:
                rows.append(row)
        if not rows:
            return
        try:
            await writer(account_id, rows)
        except Exception as error:
            log.warning(self._tag, "индекс поиска не записался", error)

    async def _remember_max(
        self,
        run: object,
        message: object,
        *,
        drop_empty: bool = False,
    ) -> None:
        """Пишет одно сообщение MAX в индекс поиска.

        Пустая правка снимает старую строку. Показ ленты и новое сообщение
        индекс не чистят: у медиа без подписи строка уже могла быть записана.

        Args:
            run: Прогон с account_id.
            message: Сообщение PyMax.
            drop_empty: True только для настоящей правки, которая стала пустой.
        """
        account_id = getattr(run, "account_id", None)
        writer = getattr(self._repository, "remember_search_messages", None)
        if not isinstance(account_id, int) or writer is None:
            return
        row = index_row_from_max(message)
        if row is None:
            if drop_empty:
                ids = message_index_ids(message)
                if ids is not None:
                    await self._forget_messages(run, ids[0], [ids[1]])
            return
        try:
            await writer(account_id, [row])
        except Exception as error:
            log.warning(self._tag, "индекс поиска не записался", error)

    async def _forget_messages(
        self,
        run: object,
        chat_id: int | None,
        message_ids: list[int],
    ) -> None:
        """Убирает удалённые сообщения из индекса этого аккаунта.

        Args:
            run: Прогон с account_id.
            chat_id: Чат MAX.
            message_ids: Какие сообщения удалили.
        """
        account_id = getattr(run, "account_id", None)
        eraser = getattr(self._repository, "forget_search_messages", None)
        if not isinstance(account_id, int) or chat_id is None or eraser is None:
            return
        if not message_ids:
            return
        try:
            await eraser(account_id, chat_id, message_ids)
        except Exception as error:
            log.warning(self._tag, "индекс поиска не очистился", error)

    async def _scan_chat_history(self, run: object, chat_id: int) -> None:
        """Один раз за сессию дочитывает историю чата и кладёт текст в индекс.

        Курсор двигается по времени любого сообщения страницы, даже если
        текста в нём нет. Повторный поиск того же чата историю не читает.

        Args:
            run: Прогон с клиентом.
            chat_id: Чат MAX.
        """
        account_id = getattr(run, "account_id", None)
        if not isinstance(account_id, int):
            return
        key = (account_id, chat_id)
        lock = self._search_scan_locks.setdefault(key, asyncio.Lock())
        async with lock:
            state = self._search_scans.get(key)
            if state is not None and state.get("done"):
                return
            await self._scan_chat_history_locked(run, chat_id, key)

    async def _scan_chat_history_locked(
        self,
        run: object,
        chat_id: int,
        key: tuple[int, int],
    ) -> None:
        """Читает ограниченное число страниц и запоминает курсор чата.

        Args:
            run: Прогон с клиентом.
            chat_id: Чат MAX.
            key: Аккаунт и чат в памяти сессии.
        """
        client = getattr(run, "client", None)
        fetch = getattr(client, "fetch_history", None)
        if fetch is None:
            self._search_scans[key] = {"done": True, "before": None}
            return
        state = self._search_scans.get(key) or {"done": False, "before": None}
        before = state.get("before")
        for _ in range(SEARCH_SCAN_PAGES):
            try:
                page = await run_idempotent_max_read(
                    client,
                    lambda point=before: fetch(
                        chat_id,
                        backward=HISTORY_UI_PAGE_SIZE,
                        from_time=point,
                    ),
                )
            except Exception as error:
                log.warning(self._tag, "история для поиска не прочиталась", error)
                self._search_scans[key] = {"done": False, "before": before}
                return
            messages = list(page or [])
            if not messages:
                self._search_scans[key] = {"done": True, "before": before}
                return
            rows = []
            oldest = None
            for message in messages:
                moment = _message_moment(message)
                if moment is not None and (oldest is None or moment < oldest):
                    oldest = moment
                row = index_row_from_max(message, chat_id)
                if row is not None:
                    rows.append(row)
            account_id = getattr(run, "account_id", None)
            writer = getattr(self._repository, "remember_search_messages", None)
            if isinstance(account_id, int) and writer is not None and rows:
                try:
                    await writer(account_id, rows)
                except Exception as error:
                    log.warning(self._tag, "индекс поиска не записался", error)
            if len(messages) < HISTORY_UI_PAGE_SIZE or oldest is None:
                self._search_scans[key] = {"done": True, "before": before}
                return
            before = next_history_from_time(oldest, before if isinstance(before, int) else None)
            if before is None:
                self._search_scans[key] = {"done": True, "before": None}
                return
            self._search_scans[key] = {"done": False, "before": before}
        self._search_scans[key] = {"done": True, "before": before}

    async def _present_search_hits(
        self,
        telegram_id: int,
        account_id: int,
        rows: list,
        query: str,
    ) -> list[dict]:
        """Собирает строки поиска: чат, сниппет и время.

        Args:
            telegram_id: Владелец, чтобы взять живой клиент для аватара.
            account_id: max_account.id.
            rows: Строки индекса.
            query: Запрос для сниппета.

        Returns:
            JSON совпадений.
        """
        chat_ids = [int(row.max_chat_id) for row in rows]
        titles_getter = getattr(self._repository, "chat_titles_for_account", None)
        titles = {}
        if titles_getter is not None:
            titles = await titles_getter(account_id, chat_ids)
        run = None
        if self._manager is not None:
            run = self._manager.ready_run(telegram_id)
        hits = []
        for row in rows:
            chat_id = int(row.max_chat_id)
            title = titles.get(chat_id) or "Чат"
            has_avatar = False
            avatar_version = ""
            if run is not None:
                chat = _find_chat(run.client, chat_id)
                if chat is not None:
                    presented = present_chat(run.client, chat)
                    title = presented["title"] or title
                    has_avatar = bool(presented["hasAvatar"])
                    avatar_version = presented["avatarVersion"]
            hits.append(
                {
                    "chatId": json_id(chat_id) or "0",
                    "messageId": json_id(row.max_message_id) or "0",
                    "time": int(row.sent_ms),
                    "text": row.text,
                    "snippet": snippet_of(row.text, query),
                    "chatTitle": title,
                    "hasAvatar": has_avatar,
                    "avatarVersion": avatar_version,
                }
            )
        return hits

    def _require(self, telegram_id: int):
        """Живой клиент этого человека.

        Args:
            telegram_id: Telegram ID.

        Returns:
            Прогон.

        Raises:
            WebAppError: Клиента нет или менеджер ещё не поднят.
        """
        if self._manager is None:
            raise WebAppError(503, "not ready")
        run = self._manager.ready_run(telegram_id)
        if run is None:
            raise WebAppError(409, "max_not_linked")
        return run

    def _require_send(self, telegram_id: int):
        """Прогон для отправки: живой или ещё переподключается.

        Args:
            telegram_id: Telegram ID.

        Returns:
            Прогон.

        Raises:
            WebAppError: Клиента нет или менеджер ещё не поднят.
        """
        if self._manager is None:
            raise WebAppError(503, "not ready")
        finder = getattr(self._manager, "run_for_send", None)
        run = finder(telegram_id) if finder is not None else self._manager.ready_run(telegram_id)
        if run is None:
            raise WebAppError(409, "max_not_linked")
        return run

    async def _history(self, client: object, chat_id: int, before: int | None) -> list:
        """Одна страница истории.

        Args:
            client: Клиент.
            chat_id: Чат.
            before: from_time или None.

        Returns:
            Сообщения как их отдал MAX.

        Raises:
            WebAppError: Метод истории отсутствует или MAX не ответил.
        """
        fetch = getattr(client, "fetch_history", None)
        if fetch is None:
            raise WebAppError(502, "max_unavailable")
        try:
            page = await run_idempotent_max_read(
                client,
                lambda: fetch(chat_id, backward=HISTORY_UI_PAGE_SIZE, from_time=before),
            )
        except Exception as error:
            log.error(self._tag, "история не прочиталась", f"chat={chat_id}", error)
            raise WebAppError(502, "max_unavailable") from error
        return list(page or [])

    async def _history_around(self, client: object, chat_id: int, message_id: int) -> list:
        """Страница истории вокруг одного сообщения.

        Args:
            client: Клиент.
            chat_id: Чат.
            message_id: Сообщение, которое нужно показать.

        Returns:
            Сообщения окна, включая само найденное.

        Raises:
            WebAppError: Сообщения нет или MAX не ответил.
        """
        getter = getattr(client, "get_message", None)
        fetch = getattr(client, "fetch_history", None)
        if getter is None or fetch is None:
            raise WebAppError(502, "max_unavailable")
        try:
            anchor = await run_idempotent_max_read(
                client,
                lambda: getter(chat_id, message_id),
            )
        except Exception as error:
            log.error(self._tag, "сообщение для перехода не прочиталось", error)
            raise WebAppError(502, "max_unavailable") from error
        if anchor is None:
            raise WebAppError(404, "missing")
        moment = _message_moment(anchor)
        try:
            page = await run_idempotent_max_read(
                client,
                lambda: fetch(
                    chat_id,
                    backward=SEARCH_AROUND_SIDE,
                    forward=SEARCH_AROUND_SIDE,
                    from_time=moment,
                ),
            )
        except Exception as error:
            log.error(self._tag, "окно истории не прочиталось", f"chat={chat_id}", error)
            raise WebAppError(502, "max_unavailable") from error
        messages = list(page or [])
        if not any(getattr(item, "id", None) == message_id for item in messages):
            messages.append(anchor)
        return messages

    async def _fallback_quote(self, client: object, chat_id: int, message_id: int) -> str:
        """Цитата исходного сообщения, если связь ответа MAX не принял.

        Args:
            client: Клиент.
            chat_id: Чат.
            message_id: На что отвечали.

        Returns:
            Строка «↩ автор: фрагмент».
        """
        message = await self._one_message(client, chat_id, message_id)
        if message is None:
            return fallback_quote(None, None)
        return fallback_quote(self._author(message, client), _reply_snippet(message))

    def _author(self, message: object, client: object) -> str:
        """Имя автора сообщения. Своё подписывается «Вы».

        Args:
            message: Сообщение MAX.
            client: Клиент с контактами.

        Returns:
            Имя или пустая строка.
        """
        raw = getattr(message, "sender", None)
        try:
            sender = int(raw) if raw is not None else None
        except (TypeError, ValueError):
            sender = None
        me = _own_id(client)
        if me is not None and sender == me:
            return "Вы"
        for user in getattr(client, "contacts", None) or []:
            if user is not None and getattr(user, "id", None) == sender:
                name = _person_name(user)
                if name:
                    return name
        return ""

    async def _ensure_forward_senders(self, client: object, messages: list) -> None:
        """Подгружает авторов пересылок, которых нет в contacts.

        Args:
            client: Клиент MAX.
            messages: Страница или одно live-сообщение.
        """
        getter = getattr(client, "get_users", None)
        if getter is None:
            return
        known: set[int] = set()
        for user in getattr(client, "contacts", None) or []:
            if user is not None:
                user_id = getattr(user, "id", None)
                if isinstance(user_id, int):
                    known.add(user_id)
        me = _own_id(client)
        if isinstance(me, int):
            known.add(me)
        missing: set[int] = set()
        for message in messages:
            for sender_id in forward_sender_ids(message):
                if sender_id not in known:
                    missing.add(sender_id)
        if not missing:
            return
        missing_ids = list(missing)
        try:
            users = await run_idempotent_max_read(
                client,
                lambda ids=missing_ids: getter(ids),
            )
        except Exception as error:
            log.warning(self._tag, "авторов пересылки не прочитал", error)
            return
        contacts = getattr(client, "contacts", None)
        if contacts is None:
            return
        for user in users or []:
            if user is None:
                continue
            user_id = getattr(user, "id", None)
            if not isinstance(user_id, int) or user_id in known:
                continue
            try:
                contacts.append(user)
            except (AttributeError, TypeError) as error:
                log.warning(self._tag, "контакты не дополнились", error)
                return
            known.add(user_id)

    async def _one_message(self, client: object, chat_id: int, message_id: int):
        """Одно сообщение для прокси файла.

        Args:
            client: Клиент.
            chat_id: Чат.
            message_id: Сообщение.

        Returns:
            Сообщение или None.
        """
        getter = getattr(client, "get_message", None)
        if getter is None:
            return None
        try:
            return await run_idempotent_max_read(
                client,
                lambda: getter(chat_id, message_id),
            )
        except Exception as error:
            log.warning(self._tag, "сообщение для файла не прочиталось", error)
            return None

    async def _attachments(
        self,
        files: list,
        voice: object | None,
        duration: int | None,
        paths: list[Path],
    ) -> list:
        """Кладёт загрузки на диск и собирает вложения PyMax.

        Args:
            files: Файлы формы.
            voice: Голосовое или None.
            duration: Длительность голосового.
            paths: Сюда дописываются пути, которые надо стереть после отправки.

        Returns:
            Список Photo, Video, File или Voice.

        Raises:
            WebAppError: Файл больше лимита.
        """
        items = []
        for upload in files:
            payload = await upload.read()
            if len(payload) > MEDIA_SIZE_LIMIT_BYTES:
                raise WebAppError(413, "file_too_large")
            suffix = Path(getattr(upload, "filename", None) or "file.bin").suffix or ".bin"
            path = self._cache.allocate(suffix)
            paths.append(path)
            path.write_bytes(payload)
            items.append(
                _as_attachment(path, getattr(upload, "content_type", None), upload.filename)
            )
        if voice is not None:
            payload = await voice.read()
            if len(payload) > MEDIA_SIZE_LIMIT_BYTES:
                raise WebAppError(413, "file_too_large")
            source = self._cache.allocate(".bin")
            paths.append(source)
            source.write_bytes(payload)
            voice_path = _prepare_voice(source, self._cache, paths)
            items.append(
                Voice(
                    path=str(voice_path),
                    name="voice.ogg",
                    duration=duration if duration and duration > 0 else 1000,
                )
            )
        return items

    async def _push_message(self, run: object, client: object, message: object, kind: str) -> bool:
        """Кладёт сообщение в сокет.

        Args:
            run: Прогон.
            client: Клиент.
            message: Сообщение.
            kind: message или edit.

        Returns:
            True, если событие ушло хотя бы в попытку отправки.
        """
        if self._hub is None or client is None:
            return False
        feed_kind = kind if kind in {"message", "edit"} else "message"
        chat_id = getattr(message, "chat_id", None)
        chat = _find_chat(client, chat_id) if chat_id is not None else None
        await self.prepare_live_message(run, client, message)
        try:
            body = present_message(message, client, chat)
        except Exception as error:
            log.error(self._tag, "сообщение не собралось", error)
            return False
        await self._hub.publish(run.telegram_id, {"type": feed_kind, "message": body})
        return True


def _hydrate_scope(run: object, client: object) -> str:
    """Область кэша MSG_GET для прогона Mini App.

    Args:
        run: Прогон с account_id.
        client: Клиент MAX.

    Returns:
        Строка области.
    """
    account_id = getattr(run, "account_id", None)
    if isinstance(account_id, int):
        return client_fetch_scope(client, account_id)
    return client_fetch_scope(client)


def _message_moment(message: object) -> int | None:
    """Время сообщения MAX в миллисекундах.

    Args:
        message: Сообщение PyMax.

    Returns:
        Миллисекунды или None, если времени нет.
    """
    raw = getattr(message, "time", None)
    try:
        moment = history_time_millis(int(raw or 0))
    except (TypeError, ValueError):
        return None
    if moment <= 0:
        return None
    return moment


def _history_ids(history: list) -> set[int]:
    """Целые id страницы истории.

    Args:
        history: Сообщения MAX.

    Returns:
        Множество id.
    """
    found: set[int] = set()
    for message in history:
        number = as_int(getattr(message, "id", None))
        if number is not None:
            found.add(number)
    return found


def _contact_row(user: object) -> dict | None:
    """Строка контакта для выбора нового чата.

    Args:
        user: Контакт PyMax или None.

    Returns:
        JSON или None, если id нет.
    """
    peer_id = getattr(user, "id", None)
    if user is None or peer_id is None:
        return None
    try:
        numeric = int(peer_id)
    except (TypeError, ValueError):
        return None
    name = _person_name(user) or "Без имени"
    phone = str(getattr(user, "phone", None) or "")
    avatar = user_avatar_url(user)
    return {
        "id": json_id(numeric) or "0",
        "name": name,
        "phone": phone,
        "hasAvatar": avatar is not None,
        "avatarVersion": _version(avatar),
    }


async def _open_saved(
    service: MiniAppService,
    run: object,
    forum: int | None,
    phone: str | None,
    user_id: int | None,
):
    """Ищет номер или берёт контакт и просит мост открыть диалог.

    Args:
        service: Mini App.
        run: Прогон.
        forum: id форума или None.
        phone: Сырой номер.
        user_id: id контакта.

    Returns:
        Результат моста.
    """
    client = run.client
    account_id = run.account_id
    bridge = service._bridge
    if phone:
        normalized = normalize_phone(phone)
        if normalized is None:
            raise WebAppError(400, "phone")
        if forum is not None:
            return await bridge.open_dialog(client, account_id, forum, normalized)
        try:
            contact = await client.search_by_phone(normalized)
        except Exception as error:
            log.warning("MiniApp", "номер не найден", error)
            raise WebAppError(404, "not_in_max") from error
        return await bridge.open_known_contact(client, account_id, None, contact)
    contact = None
    for user in getattr(client, "contacts", None) or []:
        if user is not None and getattr(user, "id", None) == user_id:
            contact = user
            break
    if contact is None:
        raise WebAppError(404, "not_in_max")
    return await bridge.open_known_contact(client, account_id, forum, contact)


def media_type_of(path: Path) -> str:
    """MIME файла по первым байтам.

    Args:
        path: Файл в кэше.

    Returns:
        Content-Type.
    """
    try:
        return sniff_media_type(path.read_bytes()[:16])
    except OSError:
        return "application/octet-stream"


async def _folders(client: object) -> list[dict]:
    """Папки MAX. Общий список и так показывает все чаты, отдельная вкладка не нужна.

    Args:
        client: Клиент с get_folders.

    Returns:
        Вкладки с непустым составом. Без метода список пустой.
    """
    tabs: list[dict] = []
    getter = getattr(client, "get_folders", None)
    if getter is None:
        return tabs
    try:
        listing = await getter(0)
    except Exception as error:
        log.warning("MiniApp", "папки не прочитались", error)
        return tabs
    for folder in getattr(listing, "folders", None) or []:
        include: list[str] = []
        for raw in getattr(folder, "include", None) or []:
            text = json_id(raw)
            if text is not None:
                include.append(text)
        title = getattr(folder, "title", None) or getattr(folder, "name", None)
        if not title or not include:
            continue
        folder_id = getattr(folder, "id", None)
        tabs.append(
            {
                "id": str(folder_id if folder_id is not None else title),
                "title": str(title),
                "chatIds": include,
            }
        )
    return tabs


def _as_attachment(path: Path, mime: str | None, name: str | None):
    """Выбирает класс PyMax по типу файла.

    Args:
        path: Файл на диске.
        mime: Content-Type загрузки.
        name: Имя файла.

    Returns:
        Photo, Video или File.
    """
    filename = name or path.name
    kind = (mime or "").lower()
    suffix = path.suffix.lower()
    try:
        image = suffix in {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}
        if kind.startswith("image/") or image:
            return Photo(path=str(path), name=filename)
        if kind.startswith("video/") or suffix in {".mp4", ".mov", ".mkv", ".webm"}:
            return Video(path=str(path), name=filename)
    except ValueError:
        pass
    return File(path=str(path), name=filename)


def _prepare_voice(source: Path, cache: MediaCache, paths: list[Path]) -> Path:
    """Перекодирует запись браузера в OGG/Opus, который ждёт отправка голоса.

    iPhone отдаёт mp4/aac, остальные браузеры — webm/opus. Без OGG голосовое
    не отправляется файлом.

    Args:
        source: Исходный файл.
        cache: Куда класть ogg.
        paths: Пути на удаление.

    Returns:
        Путь к OGG.

    Raises:
        WebAppError: ffmpeg не смог собрать OGG.
    """
    if looks_like_ogg(read_prefix(source)):
        return source
    target = cache.allocate(".ogg")
    paths.append(target)
    import subprocess

    try:
        subprocess.run(
            [
                configured_ffmpeg_binary(),
                "-y",
                "-i",
                str(source),
                "-vn",
                "-c:a",
                "libopus",
                "-b:a",
                "32k",
                "-f",
                "ogg",
                str(target),
            ],
            check=True,
            capture_output=True,
            timeout=60,
        )
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired) as error:
        log.warning("MiniApp", "голосовое не перекодировалось", type(error).__name__)
        raise WebAppError(422, "voice_convert") from error
    if not looks_like_ogg(read_prefix(target)):
        raise WebAppError(422, "voice_convert")
    return target


def _safe_int(raw: object) -> int | None:
    """Целое или None.

    Args:
        raw: Поле события.

    Returns:
        int или None.
    """
    try:
        if raw is None:
            return None
        return int(raw)
    except (TypeError, ValueError):
        return None
