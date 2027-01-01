"""Правка текста MAX без потери уже лежащих вложений.

PyMax 2.5.0 ``Client.edit_message`` при ``attachments=None`` вызывает
``_upload_attachments(None)``, получает ``[]`` и кладёт это в
``EditMessagePayload``. ``to_payload()`` оставляет пустой список, а MAX по
такому кадру снимает все вложения. Доменные вложения из ``get_message``
``_upload_attachments`` молча отбрасывает. ``attachments=None`` модель
``EditMessagePayload`` не принимает.

Поэтому для сообщения с вложениями собираем те же модели, которыми PyMax
сериализует уже загруженные файлы, и шлём ``Opcode.MSG_EDIT`` тем же
``App.invoke``, что и сам ``edit_message``. Сообщение без вложений по-прежнему
идёт через ``client.edit_message``.
"""

from pymax.api.binding import bind_api_model
from pymax.api.messages.enums import MessagePayloadKey
from pymax.api.messages.payloads import EditMessagePayload
from pymax.api.response import require_payload_item_model
from pymax.api.uploads.payloads import (
    AttachFilePayload,
    AttachPhotoPayload,
    VideoAttachPayload,
    VideoNoteAttachPayload,
    VoiceAttachPayload,
)
from pymax.exceptions import ApiError
from pymax.formatting.markdown import Formatter
from pymax.protocol import Opcode
from pymax.types.domain import Message, Poll
from pymax.types.domain.attachments.poll import PollAnswer

_SKIP_TYPES = {"CONTROL"}
_KEEP_TYPES = {"PHOTO", "VIDEO", "FILE", "AUDIO", "POLL"}


class EditAttachmentsUnsupported(Exception):
    """Вложения сообщения нельзя вернуть в кадр правки PyMax 2.5.0."""


def _attach_type(attach: object) -> str:
    """Тип вложения MAX в верхнем регистре.

    Args:
        attach: Вложение из ``get_message``.

    Returns:
        PHOTO, FILE и другие коды протокола. Пустая строка, если типа нет.
    """
    raw = getattr(attach, "type", None)
    value = getattr(raw, "value", raw)
    return str(value or "").strip().upper()


def _as_int(value: object) -> int | None:
    """Целое из поля вложения.

    Args:
        value: Сырое значение.

    Returns:
        Число или None.
    """
    if value is None or value is False:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _kept_one(attach: object, kind: str) -> object | None:
    """Одно вложение в модели, которую PyMax кладёт в кадр правки.

    Args:
        attach: Вложение из ``get_message``.
        kind: Тип в верхнем регистре.

    Returns:
        Модель PyMax или None, если токена или id нет.
    """
    if kind == "PHOTO":
        token = str(getattr(attach, "photo_token", None) or "").strip()
        if not token:
            return None
        return AttachPhotoPayload(photo_token=token)
    if kind == "FILE":
        file_id = _as_int(getattr(attach, "file_id", None))
        if file_id is None:
            return None
        return AttachFilePayload(file_id=file_id)
    if kind == "VIDEO":
        video_id = _as_int(getattr(attach, "video_id", None))
        token = str(getattr(attach, "token", None) or "")
        video_type = _as_int(getattr(attach, "video_type", None)) or 0
        if video_id is None and not token:
            return None
        if video_type == 1:
            return VideoNoteAttachPayload(video_id=video_id or 0, token=token)
        if video_id is None:
            return None
        return VideoAttachPayload(video_id=video_id, token=token, video_type=video_type)
    if kind == "AUDIO":
        token = str(getattr(attach, "token", None) or "")
        audio_id = _as_int(getattr(attach, "audio_id", None))
        if not token and audio_id is None:
            return None
        return VoiceAttachPayload(video_id=audio_id or 0, token=token)
    if kind == "POLL":
        title = str(getattr(attach, "title", None) or "").strip()
        answers = list(getattr(attach, "answers", None) or [])
        settings = getattr(attach, "settings", None)
        if not title or not answers or settings is None:
            return None
        packed = []
        for answer in answers:
            if isinstance(answer, PollAnswer):
                packed.append(answer)
                continue
            text = str(getattr(answer, "text", None) or answer or "").strip()
            if not text:
                return None
            packed.append(PollAnswer(text=text))
        return Poll(title=title, answers=packed, settings=settings)
    return None


def kept_edit_attachments(attaches: object) -> list | None:
    """Вложения, которые нужно вернуть в кадр правки текста.

    CONTROL пропускаем: это служебная пометка, не файл. Стикер, клавиатуру и
    прочие типы, которых нет в ``EditMessagePayload``, сохранить нельзя.

    Args:
        attaches: ``message.attaches`` из ``get_message``.

    Returns:
        Список моделей PyMax, пустой список если файлов нет, либо None,
        если хотя бы одно вложение нельзя передать обратно.
    """
    kept: list = []
    for attach in list(attaches or []):
        kind = _attach_type(attach)
        if kind in _SKIP_TYPES:
            continue
        if kind not in _KEEP_TYPES:
            return None
        converted = _kept_one(attach, kind)
        if converted is None:
            return None
        kept.append(converted)
    return kept


async def edit_message_keeping_attachments(
    client: object,
    chat_id: int,
    message_id: int,
    text: str,
    current: object,
) -> object:
    """Правит текст и оставляет текущие вложения на месте.

    Args:
        client: Клиент MAX.
        chat_id: Чат.
        message_id: Сообщение.
        text: Новый текст.
        current: Сообщение из ``get_message``.

    Returns:
        Новая версия сообщения.

    Raises:
        EditAttachmentsUnsupported: Вложения нельзя сохранить, правку слать нельзя.
        Exception: Ошибка клиента MAX.
    """
    kept = kept_edit_attachments(getattr(current, "attaches", None))
    if kept is None:
        raise EditAttachmentsUnsupported
    if not kept:
        editor = getattr(client, "edit_message", None)
        if editor is None:
            raise RuntimeError("edit_message missing")
        return await editor(chat_id, message_id, text=text)
    app = getattr(client, "_app", None)
    invoke = getattr(app, "invoke", None) if app is not None else None
    if invoke is None:
        raise EditAttachmentsUnsupported
    clean_text, elements = Formatter.format_markdown(text) if text else (None, [])
    frame = EditMessagePayload(
        chat_id=chat_id,
        message_id=message_id,
        text=clean_text,
        elements=elements,
        attachments=kept,
    )
    payload = frame.to_payload()
    if not payload.get("attachments"):
        raise EditAttachmentsUnsupported
    try:
        response = await invoke(int(Opcode.MSG_EDIT), payload)
    except ApiError as error:
        if error.error != "attachment.not.ready":
            raise
        response = await invoke(int(Opcode.MSG_EDIT), payload)
    message = require_payload_item_model(
        response,
        MessagePayloadKey.MESSAGE,
        Message,
    )
    if message.chat_id is None:
        message.chat_id = chat_id
    if getattr(app, "api", None) is not None:
        return bind_api_model(app, message)
    return message
