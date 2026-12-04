"""Откуда брать байты вложения. Ссылку с клиента не принимаем: только то, что вернул MAX."""

from app.webapp.cache import http_url
from app.webapp.present import attachment_kind, chat_avatar_url, user_avatar_url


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
        return http_url(getattr(attach, "lottie_url", None))
    if kind == "photo":
        return http_url(getattr(attach, "base_url", None))
    if kind in {"voice", "audio"}:
        return http_url(getattr(attach, "url", None))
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
        info = await getter(int(chat_id), int(message_id), int(media_id))
    except Exception:
        return None
    if info is None:
        return None
    return http_url(getattr(info, "url", None))
