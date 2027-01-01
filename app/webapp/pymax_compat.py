"""Дыры модели PyMax, из-за которых живой кадр MAX не разбирается.

У стикера в ответе MAX часто нет поля time. У CALLBACK-кнопок inline-клавиатуры
MAX перестал присылать intent (PyMax 2.5.0, issue #118). Здесь полям задаются
дефолты, затем пересобираются все зависимые модели ответов PyMax.

У чата в списке последнее сообщение иногда без id и type. ChatService.fetch_chats
тогда не собирает Chat, поэтому такой хвост снимается до проверки модели.
"""

from __future__ import annotations

from pymax.types.domain.attachments.keyboards.inline import (
    CallbackButton,
    InlineKeyboard,
    InlineKeyboardAttachment,
)
from pymax.types.domain.attachments.sticker import StickerAttachment
from pymax.types.domain.callback import CallbackResponse
from pymax.types.domain.chat import Chat
from pymax.types.domain.login import LoginResponse
from pymax.types.domain.message import Message
from pymax.types.events.message import MessageDeleteEvent

from app.max_runtime.reply_wire import install_reply_wire

_PATCHED = False
_CHAT_VALIDATE = Chat.model_validate


def _rebuild_dependent_models() -> None:
    for model in (
        StickerAttachment,
        CallbackButton,
        InlineKeyboard,
        InlineKeyboardAttachment,
        Message,
        Chat,
        LoginResponse,
        MessageDeleteEvent,
        CallbackResponse,
    ):
        model.model_rebuild(force=True)


def relax_incoming_models() -> None:
    """Разрешает стикер без time и CALLBACK-кнопку без intent. Идемпотентно."""
    global _PATCHED
    if _PATCHED:
        return

    StickerAttachment.model_fields["time"].default = 0

    intent_field = CallbackButton.model_fields["intent"]
    intent_field.default = None
    intent_field.annotation = str | None

    global _CHAT_VALIDATE
    _rebuild_dependent_models()
    _CHAT_VALIDATE = Chat.model_validate
    Chat.model_validate = _validate_chat  # type: ignore[method-assign]
    _PATCHED = True


def repair_short_chat_payload(item: dict) -> dict | None:
    """Убирает укороченное lastMessage, из-за которого PyMax отклоняет чат.

    Args:
        item: Сырой объект чата.

    Returns:
        Копия без битого сообщения и с messagesCount, либо None если чинить нечего.
    """
    data = dict(item)
    dropped = False
    for key in ("lastMessage", "last_message", "pinnedMessage", "pinned_message"):
        value = data.get(key)
        if isinstance(value, dict) and ("id" not in value or "type" not in value):
            data.pop(key)
            dropped = True
    if not dropped:
        return None
    new_messages = _as_int(data.get("newMessages", data.get("new_messages"))) or 0
    count = _as_int(data.get("messagesCount", data.get("messages_count"))) or 0
    if count < 1:
        data["messagesCount"] = max(new_messages, 1)
    return data


def _validate_chat(obj: object, *args: object, **kwargs: object) -> Chat:
    """Chat.model_validate с починкой короткого lastMessage.

    Args:
        obj: Словарь чата или уже модель.
        args: Позиционные аргументы pydantic.
        kwargs: Именованные аргументы pydantic.

    Returns:
        Разобранный чат.
    """
    if isinstance(obj, dict):
        repaired = repair_short_chat_payload(obj)
        if repaired is not None:
            obj = repaired
    return _CHAT_VALIDATE(obj, *args, **kwargs)


def _as_int(value: object) -> int | None:
    """Целое из поля ответа.

    Args:
        value: Что прислал MAX.

    Returns:
        int или None.
    """
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return None
    return None


relax_incoming_models()
install_reply_wire()
