"""Откуда брать байты вложения. Ссылку с клиента не принимаем: только то, что вернул MAX."""

import asyncio
import re
import time

from app.logging import log
from app.max_runtime.max_resilience import run_idempotent_max_read
from app.webapp.cache import http_url
from app.webapp.present import (
    attachment_kind,
    chat_avatar_url,
    forward_level_needs_hydration,
    forward_link_at,
    forward_media_owner,
    forward_message_envelope_candidate,
    forward_message_fetch_candidates,
    forward_message_source_candidate,
    forward_nested_is_richer,
    forward_nested_message,
    int_or_none,
    is_forward_link,
    patch_forward_nested,
    photo_direct_url,
    sticker_lottie_url,
    user_avatar_url,
)

_URL_TTL_SECONDS = 90.0
_MISS_TTL_SECONDS = 600.0
_MSG_FETCH_TTL_SECONDS = 45.0
_MSG_FETCH_CACHE_MAX = 256
_HYDRATE_TIMEOUT_SECONDS = 3.0
_HYDRATE_LIVE_TIMEOUT_SECONDS = 1.5
_MAX_FORWARD_HYDRATE_DEPTH = 5
_MAX_HYDRATE_PASSES = 5
_MISS = ""
_resolved_urls: dict[tuple[str, int, int, int], tuple[float, str]] = {}
_inflight: dict[tuple[str, int, int, int], asyncio.Task[str | None]] = {}
_message_fetch_cache: dict[tuple[str, int, int], tuple[float, object]] = {}
_message_fetch_inflight: dict[tuple[str, int, int], asyncio.Task[object | None]] = {}
_url_lock = asyncio.Lock()
_fetch_lock = asyncio.Lock()


def client_fetch_scope(client: object, account_id: int | None = None) -> str:
    """Ключ кэша MSG_GET: отдельно на каждый MAX-аккаунт.

    Args:
        client: Клиент PyMax.
        account_id: max_account.id, если известен.

    Returns:
        Строка области кэша.
    """
    if account_id is not None:
        return f"acct:{account_id}"
    session = getattr(client, "session_name", None)
    if isinstance(session, str) and session.strip():
        return f"sess:{session.strip()}"
    phone = getattr(client, "phone", None)
    if isinstance(phone, str) and phone.strip():
        return f"phone:{phone.strip()}"
    return f"client:{id(client)}"


def clear_message_fetch_cache() -> None:
    """Сбрасывает кэш MSG_GET (только тесты)."""
    _message_fetch_cache.clear()
    _message_fetch_inflight.clear()


_PassMissKey = tuple[str, int, int]


def _pass_miss_key(scope: str, chat_id: int, message_id: int) -> _PassMissKey:
    return (scope, chat_id, message_id)


async def _hydration_fetch_message(
    client: object,
    scope: str,
    chat_id: int,
    message_id: int,
    pass_misses: set[_PassMissKey] | None,
) -> object | None:
    """MSG_GET с кэшем и без повторов промахов в одном проходе гидратации.

    Args:
        client: Клиент MAX.
        scope: Область кэша.
        chat_id: Чат.
        message_id: Сообщение.
        pass_misses: Пары с None за весь вызов hydrate_forward_attachments*.

    Returns:
        Сообщение или None.
    """
    cached = _cache_get_snapshot(scope, chat_id, message_id)
    if cached is not None:
        return cached
    key = _pass_miss_key(scope, chat_id, message_id)
    if pass_misses is not None and key in pass_misses:
        return None
    full = await _cached_get_message(client, scope, chat_id, message_id)
    if full is None and pass_misses is not None:
        pass_misses.add(key)
    return full


def _fetch_cache_key(scope: str, chat_id: int, message_id: int) -> tuple[str, int, int]:
    return (scope, chat_id, message_id)


def _message_snapshot(message: object) -> object:
    """Копия сообщения для кэша, чтобы патчи одного чата не ломали другой.

    Args:
        message: Ответ MAX.

    Returns:
        Копия или то же, если скопировать нельзя.
    """
    copy_fn = getattr(message, "model_copy", None)
    if copy_fn is not None:
        try:
            return copy_fn(deep=True)
        except Exception:
            pass
    return message


def avatar_source(client: object, kind: str, entity_id: int) -> str | None:
    """Ссылка аватара чата или человека из уже загруженных данных клиента.

    Args:
        client: Клиент MAX.
        kind: chat или user.
        entity_id: id чата или пользователя.

    Returns:
        http(s)-ссылка или None.
    """
    if kind == "chat":
        for chat in getattr(client, "chats", None) or []:
            if getattr(chat, "id", None) == entity_id:
                return chat_avatar_url(client, chat)
        return None
    if kind == "user":
        for user in getattr(client, "contacts", None) or []:
            if user is not None and getattr(user, "id", None) == entity_id:
                return user_avatar_url(user)
        me = getattr(getattr(client, "me", None), "contact", None)
        if me is not None and getattr(me, "id", None) == entity_id:
            return user_avatar_url(me)
    return None


async def attachment_source_forward(
    client: object,
    envelope: object,
    forward_depth: int,
    index: int,
    role: str,
    *,
    cache_scope: str | None = None,
) -> str | None:
    """Ссылка на вложение внутри пересылки в текущем чате.

    Берёт attach из link.message (и вложенных FORWARD). Файлы и видео
    сначала спрашиваются с id исходника, при неудаче — с id обёртки.

    Args:
        client: Клиент MAX.
        envelope: Пересланное сообщение в ленте.
        forward_depth: Сколько уровней FORWARD пройти от корня.
        index: Индекс во вложениях вложенного сообщения.
        role: file, poster или lottie.
        cache_scope: Область кэша MSG_GET; без неё client_fetch_scope(client).

    Returns:
        Ссылка или None.
    """
    scope = cache_scope or client_fetch_scope(client)
    nested = await _forward_nested_for_media(
        client,
        envelope,
        forward_depth,
        cache_scope=scope,
    )
    if nested is None:
        return None
    attaches = list(getattr(nested, "attaches", None) or [])
    if index < 0 or index >= len(attaches):
        return None
    proxy = _forward_proxy_message(envelope, forward_depth, attaches)
    return await attachment_source(client, proxy, index, role)


async def _fetch_get_message_raw(
    client: object,
    chat_id: int,
    message_id: int,
) -> object | None:
    """Один MSG_GET без кэширования неудачи.

    Args:
        client: Клиент MAX.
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
        log.info(
            "Media",
            "MSG_GET не прочитался",
            f"chat={chat_id}",
            f"message={message_id}",
            f"error={getattr(error, 'error', None) or type(error).__name__}",
        )
        return None


def _cache_get_snapshot_locked(key: tuple[str, int, int]) -> object | None:
    row = _message_fetch_cache.get(key)
    if row is None or time.monotonic() - row[0] >= _MSG_FETCH_TTL_SECONDS:
        return None
    return _message_snapshot(row[1])


def _cache_get_snapshot(scope: str, chat_id: int, message_id: int) -> object | None:
    """Снимок из кэша или None."""
    return _cache_get_snapshot_locked(_fetch_cache_key(scope, chat_id, message_id))


def _cache_store_snapshot_locked(key: tuple[str, int, int], message: object) -> None:
    _message_fetch_cache[key] = (time.monotonic(), _message_snapshot(message))
    while len(_message_fetch_cache) > _MSG_FETCH_CACHE_MAX:
        oldest = min(_message_fetch_cache, key=lambda item: _message_fetch_cache[item][0])
        _message_fetch_cache.pop(oldest, None)


async def _cache_store_snapshot(scope: str, chat_id: int, message_id: int, message: object) -> None:
    """Кладёт копию успешного MSG_GET."""
    key = _fetch_cache_key(scope, chat_id, message_id)
    async with _fetch_lock:
        _cache_store_snapshot_locked(key, message)


async def _cached_get_message(
    client: object,
    scope: str,
    chat_id: int,
    message_id: int,
) -> object | None:
    """Короткий кэш удачного MSG_GET; параллельные запросы с одним ключом сходятся.

    Args:
        client: Клиент MAX.
        scope: Область кэша (аккаунт).
        chat_id: Чат.
        message_id: Сообщение.

    Returns:
        Сообщение или None.
    """
    cached = _cache_get_snapshot(scope, chat_id, message_id)
    if cached is not None:
        return cached
    key = _fetch_cache_key(scope, chat_id, message_id)
    async with _fetch_lock:
        row = _message_fetch_cache.get(key)
        if row is not None and time.monotonic() - row[0] < _MSG_FETCH_TTL_SECONDS:
            return _message_snapshot(row[1])
        pending = _message_fetch_inflight.get(key)
        if pending is None:
            pending = asyncio.create_task(_fetch_get_message_raw(client, chat_id, message_id))
            _message_fetch_inflight[key] = pending
    try:
        full = await pending
    except asyncio.CancelledError:
        async with _fetch_lock:
            if _message_fetch_inflight.get(key) is pending:
                _message_fetch_inflight.pop(key, None)
        raise
    finally:
        async with _fetch_lock:
            if _message_fetch_inflight.get(key) is pending and pending.done():
                _message_fetch_inflight.pop(key, None)
    if full is None:
        return None
    await _cache_store_snapshot(scope, chat_id, message_id, full)
    return _message_snapshot(full)


async def _batch_prefetch_messages(
    client: object,
    scope: str,
    chat_id: int,
    message_ids: list[int],
    *,
    pass_misses: set[_PassMissKey] | None = None,
) -> None:
    """Один или несколько MSG_GET на чат перед гидратацией страницы.

    Args:
        client: Клиент MAX.
        scope: Область кэша.
        chat_id: Чат.
        message_ids: id сообщений.
        pass_misses: Промахи за весь вызов hydrate_forward_attachments*.
    """
    missing = [
        message_id
        for message_id in message_ids
        if _cache_get_snapshot(scope, chat_id, message_id) is None
        and (pass_misses is None or _pass_miss_key(scope, chat_id, message_id) not in pass_misses)
    ]
    if not missing:
        return
    batch_get = getattr(client, "get_messages", None)
    if batch_get is not None:
        try:
            batch = await run_idempotent_max_read(
                client,
                lambda: batch_get(chat_id, missing),
            )
        except Exception as error:
            log.info(
                "Media",
                "пакет MSG_GET не прочитался",
                f"chat={chat_id}",
                f"count={len(missing)}",
                f"error={getattr(error, 'error', None) or type(error).__name__}",
            )
            batch = None
        if batch:
            for message in batch:
                message_id = int_or_none(getattr(message, "id", None))
                if message_id is not None:
                    await _cache_store_snapshot(scope, chat_id, message_id, message)
            found = {
                int_or_none(getattr(message, "id", None))
                for message in batch
                if int_or_none(getattr(message, "id", None)) is not None
            }
            missing = [message_id for message_id in missing if message_id not in found]
            for message_id in missing:
                key = _pass_miss_key(scope, chat_id, message_id)
                if pass_misses is not None:
                    pass_misses.add(key)
    for message_id in missing:
        if pass_misses is not None and _pass_miss_key(scope, chat_id, message_id) in pass_misses:
            continue
        await _hydration_fetch_message(client, scope, chat_id, message_id, pass_misses)
        await asyncio.sleep(0)


def _nested_from_fetch(
    full: object,
    envelope: object,
    forward_depth: int,
    chat_id: int,
    message_id: int,
) -> object | None:
    """Вложенное сообщение из ответа MSG_GET.

    Args:
        full: Ответ MAX.
        envelope: Обёртка в открытом чате.
        forward_depth: Уровень FORWARD.
        chat_id: Чат запроса.
        message_id: id запроса.

    Returns:
        Вложенное или исходное сообщение.
    """
    envelope_chat = int_or_none(getattr(envelope, "chat_id", None))
    envelope_message = int_or_none(getattr(envelope, "id", None))
    if envelope_chat == chat_id and envelope_message == message_id:
        return forward_nested_message(full, forward_depth)
    return full


async def resolve_forward_nested(
    client: object,
    envelope: object,
    forward_depth: int,
    *,
    cache_scope: str,
    include_envelope: bool = True,
    pass_misses: set[_PassMissKey] | None = None,
) -> object | None:
    """Догружает вложенную пересылку и патчит link.message на месте.

    Не более одного чтения кэша/сети на каждую пару (chat_id, message_id).

    Args:
        client: Клиент MAX.
        envelope: Сообщение-обёртка.
        forward_depth: Уровень FORWARD.
        cache_scope: Область кэша MSG_GET.
        include_envelope: Разрешить чтение по id обёртки (второй раунд).
        pass_misses: Промахи за весь вызов hydrate_forward_attachments* (без повторов).

    Returns:
        Актуальное вложенное сообщение или None.
    """
    current = forward_nested_message(envelope, forward_depth)
    if current is None or not forward_level_needs_hydration(envelope, forward_depth):
        return current
    source_pair = forward_message_source_candidate(envelope, forward_depth)
    envelope_pair = forward_message_envelope_candidate(envelope) if include_envelope else None
    candidates: list[tuple[int, int]] = []
    if source_pair is not None:
        candidates.append(source_pair)
    if envelope_pair is not None and envelope_pair not in candidates and include_envelope:
        candidates.append(envelope_pair)
    source_resolved = False
    for chat_id, message_id in candidates:
        if source_resolved and envelope_pair is not None and (chat_id, message_id) == envelope_pair:
            continue
        if not forward_level_needs_hydration(envelope, forward_depth):
            return forward_nested_message(envelope, forward_depth)
        full = await _hydration_fetch_message(
            client,
            cache_scope,
            chat_id,
            message_id,
            pass_misses,
        )
        if full is None:
            continue
        refreshed = _nested_from_fetch(full, envelope, forward_depth, chat_id, message_id)
        if refreshed is not None:
            before = forward_nested_message(envelope, forward_depth)
            if forward_nested_is_richer(refreshed, before):
                patch_forward_nested(envelope, forward_depth, refreshed)
                if source_pair is not None and (chat_id, message_id) == source_pair:
                    source_resolved = True
            current = forward_nested_message(envelope, forward_depth)
        if not forward_level_needs_hydration(envelope, forward_depth):
            return forward_nested_message(envelope, forward_depth)
    return forward_nested_message(envelope, forward_depth)


def _collect_hydration_work(messages: list) -> list[tuple[object, int]]:
    """Пары (обёртка, глубина), которым нужна гидратация.

    Args:
        messages: Страница или одно live-сообщение.

    Returns:
        Список работ без дублей.
    """
    seen: set[tuple[int, int]] = set()
    work: list[tuple[object, int]] = []
    for message in messages:
        if not is_forward_link(getattr(message, "link", None)):
            continue
        for depth in range(_MAX_FORWARD_HYDRATE_DEPTH):
            if forward_nested_message(message, depth) is None:
                break
            token = (id(message), depth)
            if token not in seen and forward_level_needs_hydration(message, depth):
                seen.add(token)
                work.append((message, depth))
    return work


async def _prefetch_hydration_work(
    client: object,
    work: list[tuple[object, int]],
    cache_scope: str,
    *,
    include_envelope: bool,
    pass_misses: set[_PassMissKey] | None = None,
) -> None:
    """Пакетный MSG_GET по чатам для списка уровней пересылки.

    Args:
        client: Клиент MAX.
        work: Пары (обёртка, глубина).
        cache_scope: Область кэша.
        include_envelope: Подмешивать id обёртки в пакет.
        pass_misses: Промахи за весь вызов hydrate_forward_attachments*.
    """
    by_chat: dict[int, set[int]] = {}
    for envelope, depth in work:
        for chat_id, message_id in forward_message_fetch_candidates(
            envelope,
            depth,
            include_envelope=include_envelope,
        ):
            by_chat.setdefault(chat_id, set()).add(message_id)
    for chat_id, message_ids in by_chat.items():
        await _batch_prefetch_messages(
            client,
            cache_scope,
            chat_id,
            sorted(message_ids),
            pass_misses=pass_misses,
        )
        await asyncio.sleep(0)


async def _hydrate_forward_attachments_inner(
    client: object,
    messages: list,
    cache_scope: str,
) -> None:
    """Гидратация без общего таймаута.

    После каждого прохода пересчитывает глубины: вложенный FORWARD может
    появиться только после MSG_GET внешней оболочки.

    Args:
        client: Клиент MAX.
        messages: Одно или несколько сообщений.
        cache_scope: Область кэша MSG_GET.
    """
    pass_misses: set[_PassMissKey] = set()
    for _pass in range(_MAX_HYDRATE_PASSES):
        work = _collect_hydration_work(messages)
        if not work:
            return
        await _prefetch_hydration_work(
            client,
            work,
            cache_scope,
            include_envelope=False,
            pass_misses=pass_misses,
        )
        for envelope, depth in work:
            await resolve_forward_nested(
                client,
                envelope,
                depth,
                cache_scope=cache_scope,
                include_envelope=False,
                pass_misses=pass_misses,
            )
            await asyncio.sleep(0)
        follow_up = _collect_hydration_work(messages)
        if not follow_up:
            return
        await _prefetch_hydration_work(
            client,
            follow_up,
            cache_scope,
            include_envelope=True,
            pass_misses=pass_misses,
        )
        for envelope, depth in follow_up:
            await resolve_forward_nested(
                client,
                envelope,
                depth,
                cache_scope=cache_scope,
                include_envelope=True,
                pass_misses=pass_misses,
            )
            await asyncio.sleep(0)


async def hydrate_forward_attachments(
    client: object,
    message: object,
    *,
    cache_scope: str,
    timeout: float = _HYDRATE_LIVE_TIMEOUT_SECONDS,
) -> None:
    """Перед present_message подтягивает baseUrl пересланных фото через MSG_GET.

    Args:
        client: Клиент MAX.
        message: Сообщение ленты, мутируется на месте.
        cache_scope: Область кэша (аккаунт).
        timeout: Секунды; по таймауту отдаём то, что уже есть.
    """
    if not is_forward_link(getattr(message, "link", None)):
        return
    try:
        await asyncio.wait_for(
            _hydrate_forward_attachments_inner(client, [message], cache_scope),
            timeout=timeout,
        )
    except TimeoutError:
        log.warning("Media", "гидратация пересылки обрезана по таймауту")
    except asyncio.CancelledError:
        raise
    except Exception as error:
        log.warning("Media", "гидратация пересылки не завершилась", error)


async def hydrate_forward_attachments_many(
    client: object,
    messages: list,
    *,
    cache_scope: str,
    timeout: float = _HYDRATE_TIMEOUT_SECONDS,
) -> None:
    """Гидратация пересылок для страницы истории или пачки live-событий.

    Args:
        client: Клиент MAX.
        messages: Сообщения MAX.
        cache_scope: Область кэша (аккаунт).
        timeout: Секунды на всю страницу.
    """
    if not messages:
        return
    try:
        await asyncio.wait_for(
            _hydrate_forward_attachments_inner(client, messages, cache_scope),
            timeout=timeout,
        )
    except TimeoutError:
        log.warning("Media", "гидратация страницы обрезана по таймауту")
    except asyncio.CancelledError:
        raise
    except Exception as error:
        log.warning("Media", "гидратация страницы не завершилась", error)


async def _forward_nested_for_media(
    client: object,
    envelope: object,
    forward_depth: int,
    *,
    cache_scope: str | None = None,
) -> object | None:
    """Вложенное сообщение пересылки; при необходимости догружает через MSG_GET.

    Args:
        client: Клиент MAX.
        envelope: Обёртка в текущем чате.
        forward_depth: Уровень FORWARD.
        cache_scope: Область кэша; без неё берётся client_fetch_scope(client).

    Returns:
        Сообщение с вложениями или None.
    """
    if forward_nested_message(envelope, forward_depth) is None:
        return None
    if not forward_level_needs_hydration(envelope, forward_depth):
        return forward_nested_message(envelope, forward_depth)
    scope = cache_scope or client_fetch_scope(client)
    return await resolve_forward_nested(
        client,
        envelope,
        forward_depth,
        cache_scope=scope,
    )


def _forward_proxy_message(
    envelope: object,
    forward_depth: int,
    attaches: list,
) -> object:
    """Сообщение для attachment_source: вложения и id исходника пересылки.

    Args:
        envelope: Сообщение в текущем чате.
        forward_depth: Уровень FORWARD.
        attaches: Полный список attaches вложенного сообщения.

    Returns:
        Объект с chat_id, id, attaches и id обёртки для повтора.
    """
    from types import SimpleNamespace

    chat_id, message_id = forward_media_owner(envelope, forward_depth)
    envelope_chat = int_or_none(getattr(envelope, "chat_id", None))
    envelope_message = int_or_none(getattr(envelope, "id", None))
    return SimpleNamespace(
        chat_id=chat_id,
        id=message_id,
        link=forward_link_at(envelope, forward_depth),
        attaches=attaches,
        envelope_chat_id=envelope_chat,
        envelope_message_id=envelope_message,
    )


async def attachment_source(
    client: object,
    message: object,
    index: int,
    role: str,
) -> str | None:
    """Прямая ссылка вложения. Видео и файл спрашиваются у MAX отдельно.

    Args:
        client: Клиент.
        message: Сообщение.
        index: Номер вложения.
        role: file, poster или lottie.

    Returns:
        Ссылка или None, если файла нет.
    """
    attaches = list(getattr(message, "attaches", None) or [])
    if index < 0 or index >= len(attaches):
        return None
    attach = attaches[index]
    kind = attachment_kind(attach)
    if role == "poster" and kind == "video":
        return http_url(getattr(attach, "thumbnail", None))
    if role == "lottie" and kind == "sticker":
        return sticker_lottie_url(attach)
    if kind == "photo":
        return photo_direct_url(attach)
    if kind in {"voice", "audio", "file", "video"}:
        return await _media_url(client, message, attach, kind)
    if kind == "sticker":
        direct = http_url(getattr(attach, "url", None))
        return direct or http_url(getattr(attach, "lottie_url", None))
    return None


def _media_owner_pairs(message: object) -> list[tuple[object, object]]:
    """Пары chat_id и message_id для запроса файла или видео.

    Args:
        message: Сообщение или прокси пересылки.

    Returns:
        Список кандидатов: сначала исходник, затем обёртка.
    """
    chat_id = getattr(message, "chat_id", None)
    message_id = getattr(message, "id", None)
    pairs: list[tuple[object, object]] = [(chat_id, message_id)]
    alt_chat = getattr(message, "envelope_chat_id", None)
    alt_message = getattr(message, "envelope_message_id", None)
    if alt_chat is not None and alt_message is not None:
        alt = (alt_chat, alt_message)
        if alt not in pairs:
            pairs.append(alt)
    return pairs


async def _media_url(client: object, message: object, attach: object, kind: str) -> str | None:
    """Ссылка на файл или видео. Пустой ответ кэшируется, повторно MAX не спрашиваем.

    Голос и файл идут в get_file_by_id. Если у вложения есть video_id, а файла нет,
    спрашиваем VIDEO_PLAY: часть роликов приходит с file-полем и наоборот.

    Args:
        client: Клиент.
        message: Сообщение.
        attach: Вложение.
        kind: voice, audio, file или video.

    Returns:
        Ссылка или None.
    """
    file_id = getattr(attach, "file_id", None)
    video_id = getattr(attach, "video_id", None)
    audio_id = getattr(attach, "audio_id", None)
    if kind in {"voice", "audio"}:
        direct = http_url(getattr(attach, "url", None))
        if direct is not None:
            return direct
    if kind == "video":
        primary = ("get_video_by_id", video_id)
        secondary = ("get_file_by_id", file_id or audio_id)
    else:
        primary = ("get_file_by_id", file_id or audio_id)
        secondary = ("get_video_by_id", video_id)
    for chat_id, message_id in _media_owner_pairs(message):
        url = await _remote_url(client, primary[0], chat_id, message_id, primary[1])
        if url is None and secondary[1] is not None and secondary[1] != primary[1]:
            url = await _remote_url(client, secondary[0], chat_id, message_id, secondary[1])
        if url is not None:
            return url
        if primary[1] is not None:
            log.info(
                "Media",
                "вложения нет",
                f"chat={chat_id}",
                f"message={message_id}",
                f"kind={kind}",
                f"type={getattr(attach, 'type', None)}",
                f"file_id={file_id}",
                f"video_id={video_id}",
                f"audio_id={audio_id}",
                f"asked={primary[0]}",
            )
    return None


async def _remote_url(
    client: object,
    method: str,
    chat_id: object,
    message_id: object,
    media_id: object,
):
    """Спрашивает у клиента временную ссылку на видео или файл.

    Args:
        client: Клиент PyMax.
        method: get_video_by_id или get_file_by_id.
        chat_id: Чат.
        message_id: Сообщение.
        media_id: id вложения.

    Returns:
        Ссылка или None.
    """
    getter = getattr(client, method, None)
    if getter is None or chat_id is None or message_id is None or media_id is None:
        return None
    try:
        key = (method, int(chat_id), int(message_id), int(media_id))
    except (TypeError, ValueError):
        return None
    async with _url_lock:
        cached = _resolved_urls.get(key)
        if cached is not None:
            age = time.monotonic() - cached[0]
            limit = _MISS_TTL_SECONDS if cached[1] == _MISS else _URL_TTL_SECONDS
            if age < limit:
                return None if cached[1] == _MISS else cached[1]
        pending = _inflight.get(key)
        if pending is None:
            pending = asyncio.create_task(_fetch_remote(client, getter, method, key))
            _inflight[key] = pending
    try:
        return await pending
    finally:
        if pending.done() and _inflight.get(key) is pending:
            _inflight.pop(key, None)


async def _fetch_remote(
    client: object,
    getter: object,
    method: str,
    key: tuple[str, int, int, int],
) -> str | None:
    """Один запрос ссылки. Удачный ответ держится короткое время.

    Args:
        getter: get_video_by_id или get_file_by_id.
        method: Имя метода, чтобы выбрать поле ответа.
        key: Метод и тройка id.

    Returns:
        Ссылка или None.
    """
    _, chat_id, message_id, media_id = key
    try:
        info = await run_idempotent_max_read(
            client,
            lambda: getter(chat_id, message_id, media_id),
        )
    except Exception as error:
        code = getattr(error, "error", None) or type(error).__name__
        log.info(
            "Media",
            "ссылка не пришла",
            f"method={method}",
            f"chat={chat_id}",
            f"message={message_id}",
            f"media={media_id}",
            f"error={code}",
        )
        _resolved_urls[key] = (time.monotonic(), _MISS)
        return None
    if info is None:
        _resolved_urls[key] = (time.monotonic(), _MISS)
        return None
    url = (
        best_video_url(info)
        if method == "get_video_by_id"
        else http_url(getattr(info, "url", None))
    )
    _resolved_urls[key] = (time.monotonic(), url or _MISS)
    return url or None


def best_video_url(info: object) -> str | None:
    """Берёт самый качественный MP4 из ответа VIDEO_PLAY.

    PyMax уже выбирает MP4_*, но если в кадре есть url=null рядом с качествами,
    модель оставляет пустой url. Тогда смотрим все поля сами.

    Args:
        info: VideoRequest или похожий объект.

    Returns:
        http(s)-ссылка или None.
    """
    raw: dict = {}
    dump = getattr(info, "model_dump", None)
    if dump is not None:
        try:
            raw.update(dump())
        except Exception:
            raw = {}
    extra = getattr(info, "model_extra", None) or {}
    if isinstance(extra, dict):
        raw.update(extra)
    if not raw:
        return http_url(getattr(info, "url", None))
    ranked: list[tuple[int, str]] = []
    plain: list[str] = []
    for key, value in raw.items():
        url = http_url(value)
        if url is None:
            continue
        match = re.fullmatch(r"mp4_(\d+)", str(key), flags=re.IGNORECASE)
        if match:
            ranked.append((int(match.group(1)), url))
        elif str(key).lower() in {"url", "dynamicurl", "dynamic_url"}:
            plain.append(url)
    if ranked:
        return max(ranked, key=lambda item: item[0])[1]
    if plain:
        return plain[0]
    return http_url(getattr(info, "url", None))
