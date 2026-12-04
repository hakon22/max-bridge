"""Исходящий ответ MAX в том же виде, что входящая связь.

PyMax 2.5.0 кладёт в MSG_SEND (opcode 64) link ``{type: REPLY, messageId: int}``
без chatId. Входящий ответ, который клиент MAX рисует цитатой, устроен иначе:
``type``, ``chatId`` и id длиннее безопасного целого JS — строкой, как у
веб-клиента. Здесь исходящий кадр приводится к этому виду на всех путях
``send_message``: текст из темы, Mini App, файл и голос.

Текст переписки в лог не пишется. Строка для сверки начинается с
``MAX reply outbound`` или ``MAX reply inbound raw``.
"""

import json
from typing import Any

from app.logging import log

_JS_SAFE = 2**53 - 1
_INSTALLED = False
_TEXT_KEYS = {"text", "elements", "localizedMessage", "message"}


def reply_message_id(value: int) -> int | str:
    """Id для link.messageId: короткое число остаётся int, снежинка — строка.

    Args:
        value: id сообщения MAX.

    Returns:
        int, если он влезает в безопасное целое JS, иначе его десятичная строка.
    """
    if abs(value) <= _JS_SAFE:
        return value
    return str(value)


def outgoing_reply_link(message_id: int, chat_id: int | None) -> dict[str, Any]:
    """Связь ответа для MSG_SEND.

    Поля те же, что у входящего link, который клиент MAX показывает цитатой:
    type REPLY, messageId и chatId. Вложенный текст исходного сообщения не
    подставляем: его дописывает сервер, а у нас его может не быть.

    Args:
        message_id: На какое сообщение отвечаем.
        chat_id: Чат, в котором оно лежит.

    Returns:
        Словарь link для payload.
    """
    link: dict[str, Any] = {
        "type": "REPLY",
        "messageId": reply_message_id(message_id),
    }
    if isinstance(chat_id, int) and not isinstance(chat_id, bool):
        link["chatId"] = chat_id
    return link


def rewrite_reply_link(payload: dict[str, Any]) -> dict[str, Any] | None:
    """Меняет link ответа в уже собранном кадре PyMax.

    Args:
        payload: Тело MSG_SEND.

    Returns:
        Новый link или None, если это не ответ.
    """
    message = payload.get("message")
    if not isinstance(message, dict):
        return None
    link = message.get("link")
    if not isinstance(link, dict) or str(link.get("type")) != "REPLY":
        return None
    raw = link.get("messageId")
    if isinstance(raw, bool) or not isinstance(raw, (int, str)):
        return None
    try:
        number = int(raw)
    except (TypeError, ValueError):
        return None
    chat_raw = payload.get("chatId")
    chat_id = chat_raw if isinstance(chat_raw, int) and not isinstance(chat_raw, bool) else None
    shaped = outgoing_reply_link(number, chat_id)
    message["link"] = shaped
    return shaped


def link_shape(value: object, depth: int = 0) -> object:
    """Форма link без текста: значение и тип каждого поля.

    Args:
        value: Кусок кадра.
        depth: Глубина, чтобы не разворачивать вложение бесконечно.

    Returns:
        JSON-совместимая структура.
    """
    if depth > 4:
        return {"t": type(value).__name__}
    if isinstance(value, dict):
        shaped: dict[str, object] = {}
        for key, item in value.items():
            name = str(key)
            if name in _TEXT_KEYS and name != "message":
                length = len(item) if hasattr(item, "__len__") else 0
                shaped[name] = {"t": type(item).__name__, "len": length}
                continue
            if name == "message" and isinstance(item, dict):
                shaped[name] = link_shape(
                    {k: v for k, v in item.items() if k not in _TEXT_KEYS},
                    depth + 1,
                )
                continue
            if name in {"attaches", "attachments"} and isinstance(item, list):
                shaped[name] = [_attach_type(piece) for piece in item[:6]]
                continue
            shaped[name] = link_shape(item, depth + 1)
        return shaped
    if isinstance(value, list):
        return [link_shape(item, depth + 1) for item in value[:6]]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return {"v": value, "t": type(value).__name__}
    return {"t": type(value).__name__}


def log_inbound_reply(frame: object) -> None:
    """Пишет сырой link входящего ответа, если он есть в кадре.

    Args:
        frame: Кадр PyMax с opcode и payload.
    """
    opcode = getattr(frame, "opcode", None)
    try:
        code = int(opcode)
    except (TypeError, ValueError):
        return
    if code != 128:
        return
    payload = getattr(frame, "payload", None)
    link = _raw_link(payload)
    if link is None:
        return
    log.info(
        "ReplyWire",
        "MAX reply inbound raw",
        f"opcode={code}",
        f"link={json.dumps(link_shape(link), ensure_ascii=False, default=str)}",
    )


def install_reply_wire() -> None:
    """Подменяет App.invoke один раз и правит link перед отправкой."""
    global _INSTALLED
    if _INSTALLED:
        return
    from pymax.app import App

    original = App.invoke

    async def invoke(self, opcode, payload, *args, **kwargs):
        link = rewrite_reply_link(payload) if isinstance(payload, dict) else None
        if link is not None:
            log.info(
                "ReplyWire",
                "MAX reply outbound",
                f"opcode={int(opcode)}",
                f"reply_to={link.get('messageId')}",
                f"link={json.dumps(link_shape(link), ensure_ascii=False, default=str)}",
            )
        response = await original(self, opcode, payload, *args, **kwargs)
        if link is not None:
            echoed = _response_link(response)
            log.info(
                "ReplyWire",
                "MAX reply response",
                f"opcode={int(opcode)}",
                f"link={echoed}",
            )
        return response

    App.invoke = invoke
    _INSTALLED = True


def _raw_link(payload: object) -> dict | None:
    """Достаёт link из кадра NOTIF_MESSAGE.

    Args:
        payload: Распакованный msgpack.

    Returns:
        Словарь link или None.
    """
    if not isinstance(payload, dict):
        return None
    message = payload.get("message")
    if isinstance(message, dict) and isinstance(message.get("link"), dict):
        return message["link"]
    link = payload.get("link")
    if isinstance(link, dict):
        return link
    return None


def _response_link(response: object) -> str:
    """Форма link из ответа сервера или null, если связи нет.

    Args:
        response: InboundFrame.

    Returns:
        JSON или строка null.
    """
    payload = getattr(response, "payload", None)
    link = _raw_link(payload if isinstance(payload, dict) else {})
    if link is None and isinstance(payload, dict):
        message = payload.get("message")
        if isinstance(message, dict):
            nested = message.get("link")
            if isinstance(nested, dict):
                link = nested
    if link is None:
        return "null"
    return json.dumps(link_shape(link), ensure_ascii=False, default=str)


def _attach_type(piece: object) -> str:
    """Короткий тип вложения без содержимого.

    Args:
        piece: Элемент attaches.

    Returns:
        Строка типа.
    """
    if isinstance(piece, dict):
        raw = piece.get("_type") or piece.get("type") or "attach"
        return str(raw)
    return type(piece).__name__
