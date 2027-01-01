"""Как чат и сообщение MAX выглядят в JSON Mini App.

Текст переписки здесь только на время ответа. В базу он не пишется.
"""

import re

from pymax.types.domain.enums import LinkType

from app.catch_up import history_time_millis
from app.delivery.bridge import (
    _chat_title,
    _chat_type,
    _find_chat,
    _own_id,
    _peers,
    _person_name,
)
from app.webapp.cache import http_url
from app.webapp.reactions import present_reactions

_KIND_LABEL = {
    "photo": "Фото",
    "video": "Видео",
    "file": "Файл",
    "voice": "Голосовое",
    "audio": "Аудио",
    "sticker": "Стикер",
    "contact": "Контакт",
    "share": "Ссылка",
    "poll": "Опрос",
    "call": "Звонок",
}
# Ключи, которые MAX кладёт в текст вместо перевода.
_I18N = {
    "welcome.saved.dialog.message": "Сохраняйте сюда сообщения, файлы и заметки.",
}
_I18N_KEY = re.compile(r"^[a-z0-9]+(?:\.[a-z0-9_]+){2,}$")
_MEDIA_KINDS = {"photo", "video", "file", "voice", "audio", "sticker"}
_STATIC_STICKER_TYPES = {"STATIC", "IMAGE", "PNG", "WEBP"}
_RASTER_SUFFIX = (".webp", ".png", ".jpg", ".jpeg", ".gif")


def attachment_kind(attach: object) -> str:
    """Тип вложения строкой, без привязки к классу PyMax.

    Args:
        attach: Вложение сообщения.

    Returns:
        photo, video, file, voice, audio, sticker или другое.
    """
    raw = getattr(attach, "type", None)
    value = getattr(raw, "value", raw)
    text = str(value or type(attach).__name__).upper()
    if "PHOTO" in text:
        return "photo"
    if "VIDEO" in text:
        return "video"
    if "STICKER" in text:
        return "sticker"
    if "AUDIO" in text or "VOICE" in text:
        return "voice"
    if "FILE" in text:
        if _audio_file_name(getattr(attach, "name", None)):
            return "voice"
        return "file"
    if "CONTACT" in text:
        return "contact"
    if "SHARE" in text:
        return "share"
    if "POLL" in text:
        return "poll"
    if "CALL" in text:
        return "call"
    if "CONTROL" in text:
        return "control"
    if "KEYBOARD" in text:
        return "keyboard"
    return "unknown"


def attachment_label(attach: object) -> str:
    """Короткая подпись вложения для списка чатов и ответа.

    Args:
        attach: Вложение.

    Returns:
        Русская подпись.
    """
    kind = attachment_kind(attach)
    if kind == "file":
        name = getattr(attach, "name", None)
        if isinstance(name, str) and name.strip():
            return name.strip()
    if kind == "contact":
        name = getattr(attach, "name", None)
        if not name:
            parts = [
                part
                for part in (
                    getattr(attach, "first_name", None),
                    getattr(attach, "last_name", None),
                )
                if part
            ]
            name = " ".join(parts)
        if name:
            return f"Контакт: {name}"
    if kind == "share":
        title = getattr(attach, "title", None) or getattr(attach, "url", None)
        if isinstance(title, str) and title.strip():
            return title.strip()
    if kind == "poll":
        title = getattr(attach, "title", None)
        if isinstance(title, str) and title.strip():
            return title.strip()
    return _KIND_LABEL.get(kind, "Вложение")


def presented_attachment_label(attach: dict) -> str:
    """Та же подпись вложения, что уходит в индекс с сообщения MAX.

    В JSON ленты у фото, видео и стикера имя часто пустое. Тогда берётся
    общее слово вида «Фото», как у `attachment_label`.

    Args:
        attach: Вложение уже собранного сообщения Mini App.

    Returns:
        Подпись для индекса.
    """
    kind = str(attach.get("kind") or "")
    raw_name = attach.get("name")
    name = raw_name.strip() if isinstance(raw_name, str) else ""
    if kind == "file" and name:
        return name
    if kind == "contact":
        if name.startswith("Контакт:"):
            return name
        if name:
            return f"Контакт: {name}"
        return "Контакт"
    if kind in {"share", "poll"} and name:
        return name
    if name and kind not in {"photo", "video", "sticker", "voice", "audio"}:
        return name
    return _KIND_LABEL.get(kind, "Вложение")


def human_text(raw: str) -> str:
    """Переводит служебный ключ MAX или оставляет обычный текст.

    Args:
        raw: Текст сообщения.

    Returns:
        Строка для человека. Пустая, если это незнакомый ключ локализации.
    """
    cleaned = " ".join(raw.split())
    if not cleaned:
        return ""
    if cleaned in _I18N:
        return _I18N[cleaned]
    if _I18N_KEY.fullmatch(cleaned):
        return ""
    return cleaned


def attach_field(attach: object, *names: str) -> object | None:
    """Поле вложения, в том числе camelCase из model_extra.

    Args:
        attach: Вложение PyMax или заглушка в тесте.
        names: Имена по приоритету.

    Returns:
        Значение или None.
    """
    for name in names:
        value = getattr(attach, name, None)
        if value is not None:
            return value
    extra = getattr(attach, "model_extra", None)
    if isinstance(extra, dict):
        for name in names:
            if name in extra and extra[name] is not None:
                return extra[name]
    return None


def photo_direct_url(attach: object) -> str | None:
    """Прямой http(s) URL фото, если MAX его прислал.

    Args:
        attach: Вложение PHOTO.

    Returns:
        Ссылка или None.
    """
    return http_url(attach_field(attach, "base_url", "baseUrl"))


def _has_media(attach: object, kind: str) -> bool:
    """Есть ли у вложения то, что можно скачать.

    Args:
        attach: Вложение.
        kind: Уже определённый тип.

    Returns:
        False для пустой карточки, которую не надо запрашивать.
    """
    if kind == "photo":
        return photo_direct_url(attach) is not None
    if kind == "sticker":
        return (
            http_url(getattr(attach, "url", None)) is not None
            or sticker_lottie_url(attach) is not None
        )
    if kind == "video":
        return getattr(attach, "video_id", None) is not None
    if kind == "file":
        return getattr(attach, "file_id", None) is not None
    if kind in {"voice", "audio"}:
        return (
            http_url(getattr(attach, "url", None)) is not None
            or getattr(attach, "file_id", None) is not None
            or getattr(attach, "audio_id", None) is not None
        )
    return False


def _keyboard_rows(attach: object) -> list[list[dict]]:
    """Кнопки inline-клавиатуры. Ссылка открывается, остальные только подпись.

    Args:
        attach: InlineKeyboardAttachment.

    Returns:
        Строки кнопок.
    """
    keyboard = getattr(attach, "keyboard", None)
    rows = getattr(keyboard, "buttons", None) or []
    result: list[list[dict]] = []
    for row in rows:
        buttons = []
        for button in row or []:
            text = str(getattr(button, "text", "") or "").strip()
            if not text:
                continue
            url = getattr(button, "url", None)
            buttons.append({"text": text, "url": url if isinstance(url, str) and url else None})
        if buttons:
            result.append(buttons)
    return result


def message_preview(message: object, *, own: bool) -> str:
    """Последняя строка чата в списке.

    Args:
        message: Последнее сообщение или None.
        own: Сообщение наше.

    Returns:
        Одна короткая строка.
    """
    if message is None:
        return ""
    link = getattr(message, "link", None)
    if is_forward_link(link):
        inner = _forward_preview_body(link)
        text = f"Переслано: {inner}" if inner else "Переслано"
    else:
        text = human_text(str(getattr(message, "text", "") or ""))
        if not text:
            attaches = list(getattr(message, "attaches", None) or [])
            preview_kinds = _MEDIA_KINDS | {"contact", "share", "poll", "call"}
            if attaches and attachment_kind(attaches[0]) in preview_kinds:
                text = attachment_label(attaches[0])
    text = " ".join(text.split())
    if own and text:
        text = f"Вы: {text}"
    return text[:140]


def user_avatar_url(user: object) -> str | None:
    """Ссылка на аватар человека, если MAX её прислал.

    Args:
        user: Контакт PyMax.

    Returns:
        http(s)-ссылка или None.
    """
    if user is None:
        return None
    for attr in ("base_url", "base_raw_url"):
        url = http_url(getattr(user, attr, None))
        if url:
            return url
    return None


def chat_avatar_url(client: object, chat: object) -> str | None:
    """Ссылка на аватар чата: иконка группы или фото собеседника.

    Args:
        client: Клиент с контактами.
        chat: Чат MAX.

    Returns:
        http(s)-ссылка или None.
    """
    for attr in ("base_icon_url", "base_raw_icon_url"):
        url = http_url(getattr(chat, attr, None))
        if url:
            return url
    if _chat_type(chat) != "DIALOG":
        return None
    for user in _peers(client, chat):
        url = user_avatar_url(user)
        if url:
            return url
    return None


def present_chat(client: object, chat: object, *, muted: bool = False) -> dict:
    """Одна строка списка чатов.

    Args:
        client: Клиент MAX.
        chat: Чат.
        muted: Звук темы выключен.

    Returns:
        JSON для списка.
    """
    me = _own_id(client)
    last = getattr(chat, "last_message", None)
    sender = getattr(last, "sender", None) if last is not None else None
    own = me is not None and sender == me
    moment = _message_time(last) or _millis(getattr(chat, "last_event_time", 0))
    avatar = chat_avatar_url(client, chat)
    unread = getattr(chat, "new_messages", 0) or 0
    try:
        unread = int(unread)
    except (TypeError, ValueError):
        unread = 0
    return {
        "id": json_id(chat.id) or "0",
        "title": _chat_title(client, chat),
        "type": _chat_type(chat) or "CHAT",
        "preview": message_preview(last, own=own),
        "time": moment or None,
        "unread": max(unread, 0),
        "muted": muted,
        "hasAvatar": avatar is not None,
        "avatarVersion": _version(avatar),
    }


def present_message(message: object, client: object, chat: object | None) -> dict:
    """Сообщение для ленты.

    Args:
        message: Сообщение MAX.
        client: Клиент, чтобы понять «своё» и имя отправителя.
        chat: Чат, чтобы понять, прочитали ли собеседники.

    Returns:
        JSON сообщения.
    """
    me = _own_id(client)
    sender = getattr(message, "sender", None)
    try:
        sender_id = int(sender) if sender is not None else None
    except (TypeError, ValueError):
        sender_id = None
    own = me is not None and sender_id == me
    forward = _forward(message, client)
    text, visual, keyboard = _message_content(message)
    status = getattr(message, "status", None)
    status_text = str(getattr(status, "value", status) or "").upper()
    return {
        "id": json_id(message.id) or "0",
        "chatId": json_id(getattr(message, "chat_id", None)),
        "senderId": json_id(sender_id),
        "senderName": None if own else _sender_name(client, sender_id),
        "text": text,
        "time": _message_time(message) or 0,
        "own": own,
        "read": peer_has_read(chat, message, me) if own else None,
        "edited": status_text == "EDITED",
        "reply": _reply(message, client),
        "forward": forward,
        "attachments": visual,
        "keyboard": keyboard,
        "reactions": present_reactions(getattr(message, "reaction_info", None)),
    }


def peer_has_read(chat: object | None, message: object, me: int | None) -> bool | None:
    """Прочитали ли исходящее. У MAX это отметка участника, не отдельный статус.

    Args:
        chat: Чат с participants.
        message: Наше сообщение.
        me: Наш id.

    Returns:
        True, False или None, если отметки нет.
    """
    if chat is None or me is None:
        return None
    raw = getattr(chat, "participants", None)
    if not isinstance(raw, dict):
        return None
    marks: list[int] = []
    for key, value in raw.items():
        try:
            user_id = int(key)
            mark = int(value)
        except (TypeError, ValueError):
            continue
        if user_id != me:
            marks.append(mark)
    if not marks:
        return None
    mark = max(marks)
    message_time = _message_time(message) or 0
    if mark > 10_000_000_000:
        return mark >= message_time
    try:
        return mark >= int(message.id)
    except (TypeError, ValueError):
        return None


def _message_content(
    message: object,
    *,
    media_chat_id: int | None = None,
    media_message_id: int | None = None,
    forward_depth: int | None = None,
    envelope_chat_id: int | None = None,
    envelope_message_id: int | None = None,
    with_keyboard: bool = True,
    unavailable_photo_note: bool = False,
) -> tuple[str, list[dict], list[list[dict]]]:
    """Текст, скачиваемые вложения и клавиатура одного сообщения.

    Args:
        message: Сообщение MAX.
        media_chat_id: Чат для пути /api/media, если вложение из пересылки.
        media_message_id: id сообщения для пути /api/media.
        forward_depth: Уровень вложенной пересылки для ?forward=.
        envelope_chat_id: Чат обёртки в открытом диалоге.
        envelope_message_id: id обёртки в открытом диалоге.
        with_keyboard: Не тащить клавиатуру из вложенной пересылки.
        unavailable_photo_note: Подпись «Фото недоступно» только для блоков пересылки.

    Returns:
        Текст, вложения и строки кнопок.
    """
    owner_chat = media_chat_id
    owner_message = media_message_id
    if owner_chat is None:
        owner_chat = int_or_none(getattr(message, "chat_id", None))
    if owner_message is None:
        owner_message = int_or_none(getattr(message, "id", None))
    visual: list[dict] = []
    notes: list[str] = []
    keyboard: list[list[dict]] = []
    for index, attach in enumerate(list(getattr(message, "attaches", None) or [])):
        kind = attachment_kind(attach)
        if kind == "keyboard":
            if with_keyboard:
                keyboard.extend(_keyboard_rows(attach))
            continue
        if kind == "control":
            continue
        if kind in {"contact", "share", "poll", "call"}:
            visual.append(
                {
                    "kind": kind,
                    "path": None,
                    "name": attachment_label(attach),
                    "width": None,
                    "height": None,
                    "durationMs": None,
                    "lottie": False,
                }
            )
            continue
        if kind not in _MEDIA_KINDS:
            continue
        if not _has_media(attach, kind):
            if kind == "photo" and unavailable_photo_note:
                notes.append("Фото недоступно")
            continue
        visual.append(
            _present_attach(
                message,
                attach,
                index,
                kind,
                media_chat_id=owner_chat,
                media_message_id=owner_message,
                forward_depth=forward_depth,
                envelope_chat_id=envelope_chat_id,
                envelope_message_id=envelope_message_id,
            )
        )
    text = human_text(str(getattr(message, "text", "") or ""))
    if notes:
        extra = "\n".join(notes)
        text = f"{text}\n{extra}".strip() if text else extra
    return text, visual, keyboard


def _present_attach(
    message: object,
    attach: object,
    index: int,
    kind: str,
    *,
    media_chat_id: int | None = None,
    media_message_id: int | None = None,
    forward_depth: int | None = None,
    envelope_chat_id: int | None = None,
    envelope_message_id: int | None = None,
) -> dict:
    """Описание вложения. Сам файл забирается отдельным запросом.

    Args:
        message: Сообщение-владелец.
        attach: Вложение.
        index: Позиция во вложениях.
        kind: Уже определённый тип.
        media_chat_id: Чат исходника пересылки для прокси.
        media_message_id: id исходного сообщения для прокси.
        forward_depth: Уровень FORWARD для query forward=.
        envelope_chat_id: Сообщение в текущем чате.
        envelope_message_id: id обёртки.

    Returns:
        JSON вложения.
    """
    path = None
    if (
        forward_depth is not None
        and envelope_chat_id is not None
        and envelope_message_id is not None
    ):
        path = (
            f"/api/media/{envelope_chat_id}/{envelope_message_id}/{index}?forward={forward_depth}"
        )
    else:
        chat_id = media_chat_id
        message_id = media_message_id
        if chat_id is None:
            chat_id = int_or_none(getattr(message, "chat_id", None))
        if message_id is None:
            message_id = int_or_none(getattr(message, "id", None))
        if chat_id is not None and message_id is not None:
            path = f"/api/media/{chat_id}/{message_id}/{index}"
    duration = _duration_ms(getattr(attach, "duration", None))
    name = getattr(attach, "name", None)
    poster = kind == "video" and http_url(getattr(attach, "thumbnail", None)) is not None
    return {
        "kind": kind,
        "path": path,
        "name": name if isinstance(name, str) else None,
        "width": int_or_none(getattr(attach, "width", None)),
        "height": int_or_none(getattr(attach, "height", None)),
        "durationMs": duration,
        "lottie": kind == "sticker" and sticker_lottie_url(attach) is not None,
        "poster": poster,
        "wave": _wave(attach),
    }


def sticker_lottie_url(attach: object) -> str | None:
    """Ссылка на Lottie, только если стикер и правда анимированный.

    Статичный стикер часто приходит с lottieUrl, по которому файла нет.
    Такой адрес не отдаём: иначе клиент дважды спрашивает пустой ролик.

    Args:
        attach: Вложение стикера.

    Returns:
        http(s)-ссылка или None.
    """
    extra = getattr(attach, "model_extra", None) or {}
    if not isinstance(extra, dict):
        extra = {}
    raw_type = (
        getattr(attach, "sticker_type", None)
        or extra.get("stickerType")
        or extra.get("sticker_type")
    )
    kind = str(raw_type or "").strip().upper()
    if kind in _STATIC_STICKER_TYPES:
        return None
    for value in (
        getattr(attach, "lottie_url", None),
        extra.get("lottieUrl"),
        extra.get("lottie_url"),
        extra.get("lottie"),
    ):
        url = http_url(value)
        if url is None:
            continue
        path = url.split("?", 1)[0].lower()
        if path.endswith(_RASTER_SUFFIX):
            continue
        return url
    return None


def _audio_file_name(name: object) -> bool:
    """Файл с голосовым именем, которое MAX сохранил как обычный файл.

    Args:
        name: Имя вложения.

    Returns:
        True для ogg, opus, webm, m4a, mp3, aac и wav.
    """
    if not isinstance(name, str):
        return False
    lowered = name.strip().lower()
    return lowered.endswith((".ogg", ".opus", ".webm", ".m4a", ".mp3", ".aac", ".wav"))


def _wave(attach: object) -> str | None:
    """Амплитуды голосового, если MAX их прислал.

    Args:
        attach: Вложение.

    Returns:
        Строка wave или None.
    """
    raw = getattr(attach, "wave", None)
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    return None


def _link_kind(link: object) -> str | None:
    """Тип связи REPLY или FORWARD строкой.

    Args:
        link: Поле message.link.

    Returns:
        Верхний регистр или None.
    """
    raw = getattr(link, "type", None)
    value = getattr(raw, "value", raw)
    if value is None:
        return None
    return str(value).upper()


def _is_reply_link(link: object | None) -> bool:
    """Связь ответа, а не пересылки.

    Args:
        link: Поле message.link.

    Returns:
        True только для REPLY.
    """
    if link is None:
        return False
    kind = _link_kind(link)
    return kind == LinkType.REPLY.value


def _forward_preview_body(link: object) -> str:
    """Короткий текст или подпись вложения из пересланного сообщения.

    Args:
        link: ForwardLink.

    Returns:
        Тело без префикса «Переслано» или пустая строка.
    """
    nested = getattr(link, "message", None)
    if nested is None:
        return ""
    text = human_text(str(getattr(nested, "text", "") or ""))
    text = " ".join(text.split())
    if text:
        return text[:100]
    attaches = list(getattr(nested, "attaches", None) or [])
    preview_kinds = _MEDIA_KINDS | {"contact", "share", "poll", "call"}
    if attaches and attachment_kind(attaches[0]) in preview_kinds:
        return attachment_label(attaches[0])
    inner_link = getattr(nested, "link", None)
    if is_forward_link(inner_link):
        return _forward_preview_body(inner_link)
    return ""


def is_forward_link(link: object | None) -> bool:
    """Связь пересылки.

    Args:
        link: Поле message.link.

    Returns:
        True только для FORWARD.
    """
    if link is None:
        return False
    kind = _link_kind(link)
    return kind == LinkType.FORWARD.value


def forward_sender_ids(message: object) -> list[int]:
    """id отправителей на всех уровнях FORWARD.

    Args:
        message: Сообщение ленты.

    Returns:
        Уникальные sender без повторов, порядок не важен.
    """
    found: list[int] = []
    link = getattr(message, "link", None)
    while is_forward_link(link):
        nested = getattr(link, "message", None)
        if nested is None:
            break
        sender_id = int_or_none(getattr(nested, "sender", None))
        if sender_id is not None and sender_id not in found:
            found.append(sender_id)
        link = getattr(nested, "link", None)
    return found


def forward_link_at(envelope: object, forward_depth: int) -> object | None:
    """ForwardLink на заданной глубине от корневой обёртки.

    Args:
        envelope: Сообщение в текущем чате.
        forward_depth: 0 — корневая связь FORWARD.

    Returns:
        Связь или None.
    """
    if forward_depth < 0:
        return None
    link = getattr(envelope, "link", None)
    if not is_forward_link(link):
        return None
    remaining = forward_depth
    while remaining > 0:
        nested = getattr(link, "message", None)
        if nested is None:
            return None
        inner = getattr(nested, "link", None)
        if not is_forward_link(inner):
            return None
        link = inner
        remaining -= 1
    return link


def forward_media_owner(envelope: object, forward_depth: int) -> tuple[int | None, int | None]:
    """Чат и id для VIDEO_PLAY и FILE_DOWNLOAD пересланного вложения.

      У исходного личного чата в payload часто ``chat_id`` вложенного сообщения
    или ``ForwardLink`` положительный. ``chat_id == 0`` значит скрытый источник:
    MAX ждёт пару обёртки в открытом диалоге, а не ``(open_chat, nested.id)``.

      Args:
          envelope: Сообщение-обёртка в открытом диалоге.
          forward_depth: Уровень FORWARD.

      Returns:
          Пара chat_id, message_id для первой попытки прокси.
    """
    nested = forward_nested_message(envelope, forward_depth)
    if nested is None:
        return None, None
    envelope_chat = int_or_none(getattr(envelope, "chat_id", None))
    envelope_message = int_or_none(getattr(envelope, "id", None))
    nested_chat = int_or_none(getattr(nested, "chat_id", None))
    nested_message = int_or_none(getattr(nested, "id", None))
    link = forward_link_at(envelope, forward_depth)
    link_chat = int_or_none(getattr(link, "chat_id", None)) if link is not None else None
    chat_id = nested_chat if nested_chat is not None else link_chat
    message_id = nested_message
    if chat_id == 0:
        chat_id = envelope_chat
        message_id = envelope_message
    elif chat_id is None:
        chat_id = envelope_chat
        if message_id is None:
            message_id = envelope_message
    elif message_id is None:
        message_id = envelope_message
    return chat_id, message_id


def forward_message_source_candidate(
    envelope: object,
    forward_depth: int,
) -> tuple[int, int] | None:
    """Исходный чат и id вложенного сообщения пересылки.

    Args:
        envelope: Обёртка в открытом чате.
        forward_depth: Уровень FORWARD.

    Returns:
        Пара (chat_id, message_id) или None.
    """
    nested = forward_nested_message(envelope, forward_depth)
    if nested is None:
        return None
    nested_chat = int_or_none(getattr(nested, "chat_id", None))
    nested_message = int_or_none(getattr(nested, "id", None))
    link = forward_link_at(envelope, forward_depth)
    link_chat = int_or_none(getattr(link, "chat_id", None)) if link is not None else None
    source_chat = nested_chat if nested_chat is not None else link_chat
    if source_chat in (None, 0) or nested_message is None:
        return None
    return (source_chat, nested_message)


def forward_message_envelope_candidate(envelope: object) -> tuple[int, int] | None:
    """Чат и id обёртки в открытом диалоге.

    Args:
        envelope: Сообщение-обёртка.

    Returns:
        Пара или None.
    """
    envelope_chat = int_or_none(getattr(envelope, "chat_id", None))
    envelope_message = int_or_none(getattr(envelope, "id", None))
    if envelope_chat is None or envelope_message is None:
        return None
    return (envelope_chat, envelope_message)


def forward_message_fetch_candidates(
    envelope: object,
    forward_depth: int,
    *,
    include_envelope: bool = True,
) -> list[tuple[int, int]]:
    """Куда сходить MSG_GET, чтобы добрать вложения пересылки.

    Args:
        envelope: Обёртка в открытом чате.
        forward_depth: Уровень FORWARD.
        include_envelope: Добавлять пару обёртки (второй раунд).

    Returns:
        Уникальные пары (chat_id, message_id) в порядке приоритета.
    """
    found: list[tuple[int, int]] = []
    seen: set[tuple[int, int]] = set()
    source = forward_message_source_candidate(envelope, forward_depth)
    if source is not None:
        seen.add(source)
        found.append(source)
    if include_envelope:
        envelope_pair = forward_message_envelope_candidate(envelope)
        if envelope_pair is not None and envelope_pair not in seen:
            found.append(envelope_pair)
    return found


def forward_level_needs_hydration(envelope: object, forward_depth: int) -> bool:
    """Нужен ли MSG_GET для этого уровня пересылки перед present_message.

    Текстовая пересылка без вложений не трогается. Пустая оболочка без текста
    или фото без baseUrl — да. Пустая оболочка с вложенным FORWARD уже несёт
    структуру и сама по себе не требует догрузки.

    Args:
        envelope: Сообщение-обёртка.
        forward_depth: Уровень FORWARD.

    Returns:
        True, если есть смысл догружать.
    """
    nested = forward_nested_message(envelope, forward_depth)
    if nested is None:
        return False
    attaches = list(getattr(nested, "attaches", None) or [])
    text = human_text(str(getattr(nested, "text", "") or "")).strip()
    if not attaches:
        if is_forward_link(getattr(nested, "link", None)):
            return False
        return not text
    for attach in attaches:
        if attachment_kind(attach) == "photo" and photo_direct_url(attach) is None:
            return True
    return False


def _forward_nested_hydration_score(nested: object) -> int:
    """Насколько полезен вложенный узел для present после MSG_GET.

    Args:
        nested: Сообщение на уровне FORWARD.

    Returns:
        Больше — богаче (вложенная пересылка, url фото, текст).
    """
    score = 0
    if is_forward_link(getattr(nested, "link", None)):
        score += 16
    text = human_text(str(getattr(nested, "text", "") or "")).strip()
    if text:
        score += 4
    for attach in list(getattr(nested, "attaches", None) or []):
        kind = attachment_kind(attach)
        if kind == "photo":
            score += 8 if photo_direct_url(attach) is not None else 1
        elif kind:
            score += 3
    return score


def forward_nested_is_richer(candidate: object, current: object | None) -> bool:
    """Можно ли безопасно заменить текущий вложенный узел ответом MSG_GET.

    Args:
        candidate: Кандидат из сети.
        current: Уже известное вложенное сообщение.

    Returns:
        True, если кандидат строго информативнее.
    """
    if current is None:
        return True
    return _forward_nested_hydration_score(candidate) > _forward_nested_hydration_score(current)


def patch_forward_nested(envelope: object, forward_depth: int, nested: object) -> None:
    """Подменяет вложенное сообщение пересылки после MSG_GET.

    Args:
        envelope: Сообщение-обёртка.
        forward_depth: Уровень FORWARD.
        nested: Обновлённое вложенное сообщение.
    """
    link = forward_link_at(envelope, forward_depth)
    if link is None:
        return
    current = forward_nested_message(envelope, forward_depth)
    if not forward_nested_is_richer(nested, current):
        return
    try:
        link.message = nested
    except Exception:
        pass


def forward_depth_count(envelope: object) -> int:
    """Сколько уровней FORWARD у сообщения, включая корневой.

    Args:
        envelope: Сообщение ленты.

    Returns:
        Число уровней или 0.
    """
    count = 0
    depth = 0
    while forward_nested_message(envelope, depth) is not None:
        count += 1
        depth += 1
    return count


def forward_nested_message(envelope: object, forward_depth: int) -> object | None:
    """Вложенное сообщение пересылки на заданной глубине.

    Args:
        envelope: Сообщение в текущем чате с link.type FORWARD.
        forward_depth: 0 — link.message, 1 — link.message.link.message и т.д.

    Returns:
        Сообщение MAX или None.
    """
    if forward_depth < 0:
        return None
    link = getattr(envelope, "link", None)
    if not is_forward_link(link):
        return None
    nested = getattr(link, "message", None)
    if nested is None:
        return None
    remaining = forward_depth
    while remaining > 0:
        inner = getattr(nested, "link", None)
        if not is_forward_link(inner):
            return None
        nested = getattr(inner, "message", None)
        if nested is None:
            return None
        remaining -= 1
    return nested


def _forward(message: object, client: object) -> dict | None:
    """Полное содержимое пересылки, в том числе вложенное.

    Поля ForwardLink из maxapi-python: chat_name, chat_id, message с текстом и
    attaches; у вложенного сообщения свой link может снова быть FORWARD.

    Args:
        message: Сообщение с link.
        client: Клиент для имён контактов.

    Returns:
        Блок пересылки или None.
    """
    link = getattr(message, "link", None)
    if not is_forward_link(link):
        return None
    return _forward_block(link, client, envelope=message, depth=0)


def _forward_block(
    link: object,
    client: object,
    *,
    envelope: object,
    depth: int,
) -> dict | None:
    """Один уровень пересланного сообщения.

    Args:
        link: ForwardLink.
        client: Клиент MAX.

    Returns:
        JSON блока или None.
    """
    nested = getattr(link, "message", None)
    if nested is None:
        return None
    envelope_chat = int_or_none(getattr(envelope, "chat_id", None))
    envelope_message = int_or_none(getattr(envelope, "id", None))
    text, attachments, _keyboard = _message_content(
        nested,
        forward_depth=depth,
        envelope_chat_id=envelope_chat,
        envelope_message_id=envelope_message,
        with_keyboard=False,
        unavailable_photo_note=True,
    )
    inner = None
    inner_link = getattr(nested, "link", None)
    if is_forward_link(inner_link):
        inner = _forward_block(
            inner_link,
            client,
            envelope=envelope,
            depth=depth + 1,
        )
    source = _forward_source(link, nested, client)
    block: dict = {
        **source,
        "text": text,
        "attachments": attachments,
        "nested": inner,
    }
    return block


def _forward_source(link: object, nested: object, client: object) -> dict:
    """Имя и аватар автора пересылки для шапки, как в Telegram.

    Args:
        link: ForwardLink.
        nested: Вложенное сообщение.
        client: Клиент MAX.

    Returns:
        Поля sourceName, sourceAvatarKind, sourceAvatarId и т.д.
    """
    if _forward_use_chat_avatar(link, client):
        source_chat_id = int_or_none(getattr(link, "chat_id", None))
        named = getattr(link, "chat_name", None)
        title = None
        if isinstance(named, str) and named.strip():
            title = named.strip()
        elif source_chat_id is not None:
            source_chat = _find_chat(client, source_chat_id)
            title = _chat_title(client, source_chat) if source_chat is not None else None
        title = title or "Канал"
        icon = http_url(getattr(link, "chat_icon_url", None))
        has_avatar = False
        version = ""
        if icon:
            has_avatar = True
            version = _version(icon)
        elif source_chat_id is not None:
            source_chat = _find_chat(client, source_chat_id)
            remote = chat_avatar_url(client, source_chat) if source_chat is not None else None
            if remote:
                has_avatar = True
                version = _version(remote)
        return {
            "sourceName": title,
            "sourceAvatarKind": "CHAT",
            "sourceAvatarId": json_id(source_chat_id),
            "sourceAvatarTitle": title,
            "sourceHasAvatar": has_avatar,
            "sourceAvatarVersion": version,
        }
    sender_id = int_or_none(getattr(nested, "sender", None))
    name = _nested_author(nested, client)
    title = name or ""
    user = _contact_user(client, sender_id)
    avatar = user_avatar_url(user) if user is not None else None
    return {
        "sourceName": name,
        "sourceAvatarKind": "USER" if sender_id is not None else None,
        "sourceAvatarId": json_id(sender_id),
        "sourceAvatarTitle": title,
        "sourceHasAvatar": avatar is not None,
        "sourceAvatarVersion": _version(avatar),
    }


def _forward_use_chat_avatar(link: object, client: object) -> bool:
    """Шапка пересылки с аватаром канала или группы, а не пользователя.

    Args:
        link: ForwardLink.
        client: Клиент с загруженными чатами.

    Returns:
        True для канала и группы.
    """
    source_chat_id = int_or_none(getattr(link, "chat_id", None))
    if source_chat_id is None or source_chat_id <= 0:
        return False
    source_chat = _find_chat(client, source_chat_id)
    kind = _chat_type(source_chat) if source_chat is not None else None
    named = getattr(link, "chat_name", None)
    has_name = isinstance(named, str) and bool(named.strip())
    if kind == "DIALOG":
        return False
    if kind in {"CHANNEL", "CHAT"}:
        return True
    icon = http_url(getattr(link, "chat_icon_url", None))
    if icon and has_name:
        return True
    if has_name and kind is None:
        return True
    return False


def _contact_user(client: object, user_id: int | None) -> object | None:
    """Контакт по id, включая свой профиль.

    Args:
        client: Клиент MAX.
        user_id: id человека.

    Returns:
        User PyMax или None.
    """
    if user_id is None:
        return None
    me = getattr(getattr(client, "me", None), "contact", None)
    if me is not None and getattr(me, "id", None) == user_id:
        return me
    for user in getattr(client, "contacts", None) or []:
        if user is not None and getattr(user, "id", None) == user_id:
            return user
    return None


def _reply(message: object, client: object) -> dict | None:
    """Короткая цитата ответа. Пересылка живёт в forward.

    У ответа MAX нет имени чата в связи: автор берётся из исходного сообщения.
    Своё сообщение подписывается «Вы», в том числе отправленное из Mini App.

    Args:
        message: Сообщение с link.
        client: Клиент, чтобы отличить своё и найти контакт.

    Returns:
        Короткая цитата или None.
    """
    link = getattr(message, "link", None)
    if not _is_reply_link(link):
        return None
    return _reply_from_link(link, client)


def _reply_from_link(link: object, client: object) -> dict | None:
    """Цитата из уже разобранной связи REPLY.

    Args:
        link: ReplyLink.
        client: Клиент MAX.

    Returns:
        Короткая цитата или None.
    """
    nested = getattr(link, "message", None)
    if nested is None:
        return None
    text = human_text(str(getattr(nested, "text", "") or ""))
    if not text:
        attaches = list(getattr(nested, "attaches", None) or [])
        text = attachment_label(attaches[0]) if attaches else ""
    named = getattr(link, "chat_name", None)
    if isinstance(named, str) and named.strip():
        sender = named.strip()
    else:
        sender = _nested_author(nested, client)
    return {
        "messageId": json_id(getattr(nested, "id", None)),
        "text": text[:200],
        "senderName": sender,
    }


def _nested_author(nested: object, client: object) -> str | None:
    """Имя автора исходного сообщения.

    Args:
        nested: Сообщение, на которое ответили.
        client: Клиент.

    Returns:
        «Вы», имя контакта или None.
    """
    sender_id = int_or_none(getattr(nested, "sender", None))
    me = _own_id(client)
    if me is not None and sender_id == me:
        return "Вы"
    return _sender_name(client, sender_id)


def _display_person_name(user: object) -> str | None:
    """Имя человека: names, иначе first_name из профиля.

    Args:
        user: User PyMax или заглушка.

    Returns:
        Имя или None.
    """
    if user is None:
        return None
    try:
        name = _person_name(user)
    except (AttributeError, TypeError):
        name = None
    if name:
        return name
    parts = [
        part
        for part in (getattr(user, "first_name", None), getattr(user, "last_name", None))
        if part
    ]
    if parts:
        return " ".join(parts)
    return None


def _sender_name(client: object, sender_id: int | None) -> str | None:
    """Имя отправителя из контактов.

    Args:
        client: Клиент.
        sender_id: id отправителя.

    Returns:
        Имя или None.
    """
    if sender_id is None:
        return None
    user = _contact_user(client, sender_id)
    if user is None:
        return None
    me = _own_id(client)
    if me is not None and sender_id == me:
        return _display_person_name(user) or "Вы"
    return _display_person_name(user)


def _message_time(message: object | None) -> int:
    """Время сообщения в миллисекундах.

    Args:
        message: Сообщение или None.

    Returns:
        Миллисекунды или 0.
    """
    if message is None:
        return 0
    try:
        raw = int(getattr(message, "time", 0) or 0)
    except (TypeError, ValueError):
        return 0
    if raw <= 0:
        return 0
    return history_time_millis(raw)


def _millis(raw: object) -> int:
    """Приводит время чата к миллисекундам.

    Args:
        raw: Секунды или миллисекунды.

    Returns:
        Миллисекунды или 0.
    """
    try:
        value = int(raw or 0)
    except (TypeError, ValueError):
        return 0
    if value <= 0:
        return 0
    return history_time_millis(value)


def _duration_ms(raw: object) -> int | None:
    """Длительность в миллисекундах. Короткое число считаем секундами.

    Args:
        raw: Поле duration.

    Returns:
        Миллисекунды или None.
    """
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    if value < 1000:
        return value * 1000
    return value


def json_id(raw: object) -> str | None:
    """Десятичная строка id MAX.

    Число в JSON Mini App округляется после 2^53. Строка сохраняет id целиком.

    Args:
        raw: id сообщения, чата, пользователя или файла.

    Returns:
        Строка цифр или None.
    """
    number = int_or_none(raw)
    if number is None:
        return None
    return str(number)


def int_or_none(raw: object) -> int | None:
    """Целое или None.

    Args:
        raw: Что пришло из MAX.

    Returns:
        int или None.
    """
    try:
        if raw is None:
            return None
        return int(raw)
    except (TypeError, ValueError):
        return None


def _version(url: str | None) -> str:
    """Короткий хвост ссылки, чтобы клиент переспросил картинку.

    Args:
        url: Ссылка аватара.

    Returns:
        12 символов или пустая строка.
    """
    if not url:
        return ""
    import hashlib

    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
