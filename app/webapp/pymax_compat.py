"""Дыры модели PyMax, из-за которых живой кадр MAX не разбирается.

У стикера в ответе MAX часто нет поля time. StickerAttachment считает его
обязательным, и всё сообщение тогда отбрасывается. Здесь полю даётся ноль,
и схема Message собирается заново.
"""

from pymax.types.domain.attachments.sticker import StickerAttachment
from pymax.types.domain.message import Message

from app.max_runtime.reply_wire import install_reply_wire


def relax_incoming_models() -> None:
    """Разрешает стикер без time. Повторный вызов ничего не меняет."""
    field = StickerAttachment.model_fields["time"]
    if field.default == 0:
        return
    field.default = 0
    StickerAttachment.model_rebuild(force=True)
    Message.model_rebuild(force=True)


relax_incoming_models()
install_reply_wire()
