"""Дыры модели PyMax, из-за которых живой кадр MAX не разбирается.

У стикера в ответе MAX часто нет поля time. У CALLBACK-кнопок inline-клавиатуры
MAX перестал присылать intent (PyMax 2.5.0, issue #118). Здесь полям задаются
дефолты, затем пересобираются все зависимые модели ответов PyMax.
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

from app.max_runtime.max_resilience import install_max_resilience
from app.max_runtime.reply_wire import install_reply_wire

_PATCHED = False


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

    _rebuild_dependent_models()
    _PATCHED = True


relax_incoming_models()
install_reply_wire()
install_max_resilience()
