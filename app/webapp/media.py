"""Откуда брать байты вложения. Ссылку с клиента не принимаем: только то, что вернул MAX."""

import asyncio
import re
import time

from app.webapp.cache import http_url
from app.webapp.present import (
    attachment_kind,
    chat_avatar_url,
    sticker_lottie_url,
    user_avatar_url,
)

_URL_TTL_SECONDS = 90.0
_resolved_urls: dict[tuple[str, int, int, int], tuple[float, str]] = {}
_inflight: dict[tuple[str, int, int, int], asyncio.Task[str | None]] = {}
_url_lock = asyncio.Lock()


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
        return http_url(getattr(attach, "base_url", None))
    if kind in {"voice", "audio"}:
        direct = http_url(getattr(attach, "url", None))
        if direct is not None:
            return direct
        file_id = getattr(attach, "file_id", None)
        if file_id is None:
            return None
        return await _remote_url(
            client,
            "get_file_by_id",
            getattr(message, "chat_id", None),
            getattr(message, "id", None),
            file_id,
        )
    if kind == "sticker":
        direct = http_url(getattr(attach, "url", None))
        return direct or http_url(getattr(attach, "lottie_url", None))
    if kind == "video":
        return await _remote_url(
            client,
            "get_video_by_id",
            getattr(message, "chat_id", None),
            getattr(message, "id", None),
            getattr(attach, "video_id", None),
        )
    if kind == "file":
        return await _remote_url(
            client,
            "get_file_by_id",
            getattr(message, "chat_id", None),
            getattr(message, "id", None),
            getattr(attach, "file_id", None),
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
        if cached is not None and time.monotonic() - cached[0] < _URL_TTL_SECONDS:
            return cached[1]
        pending = _inflight.get(key)
        if pending is None:
            pending = asyncio.create_task(_fetch_remote(getter, method, key))
            _inflight[key] = pending
    try:
        return await pending
    finally:
        if pending.done() and _inflight.get(key) is pending:
            _inflight.pop(key, None)


async def _fetch_remote(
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
        info = await getter(chat_id, message_id, media_id)
    except Exception:
        return None
    if info is None:
        return None
    url = (
        best_video_url(info)
        if method == "get_video_by_id"
        else http_url(getattr(info, "url", None))
    )
    if url:
        _resolved_urls[key] = (time.monotonic(), url)
    return url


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
