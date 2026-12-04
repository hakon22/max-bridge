"""Исходящий ответ MAX и запасной текст, если сервер связь не принял.

PyMax 2.5.0 кладёт link внутрь ``message``: ``{type: REPLY, messageId: int}``,
без chatId. Веб-клиенты делают то же. Строковый messageId сервер отвергает
(``Expected number``). Во входящем ответе в диалоге связь такая:
``{type: REPLY, message: {...}, chatId: 0}``. Id диалога в link сервер выбрасывает
молча, и в ответе на opcode 64 поле link пустое.

Поэтому в диалоге шлём ``messageId`` числом и ``chatId: 0``. В группе и канале
chatId не добавляем: открытые клиенты его в REPLY не кладут. Вложенное исходное
сообщение не подставляем, его дописывает сервер.

Если кадр не приняли и сокет оборвался, текст не теряется: после переподключения
уходит обычное сообщение с первой строкой «↩ автор: фрагмент». Уже принятое
сообщение с пустым link второй раз не шлём.

Текст переписки в лог не пишется. Строки для сверки:
``MAX reply outbound``, ``MAX reply response``, ``MAX выбросил связь ответа``,
``MAX reply inbound raw``.
"""

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from typing import Any

from pymax.exceptions import ApiError

from app.logging import log

_INSTALLED = False
_TEXT_KEYS = {"text", "elements", "localizedMessage", "message"}
_RECONNECT_WAIT_SECONDS = 20.0
_RECONNECT_STEP_SECONDS = 0.2


def outgoing_reply_link(message_id: int, *, dialog: bool) -> dict[str, Any]:
    """Связь ответа для MSG_SEND. link лежит внутри message, не в корне кадра.

    messageId всегда int: msgpack уносит его как int64. В диалоге chatId равен 0,
    как у входящей цитаты. В группе и канале поля chatId нет.

    Args:
        message_id: На какое сообщение отвечаем.
        dialog: Чат с типом DIALOG.

    Returns:
        Словарь link для payload.message.
    """
    link: dict[str, Any] = {
        "type": "REPLY",
        "messageId": int(message_id),
    }
    if dialog:
        link["chatId"] = 0
    return link


def rewrite_reply_link(payload: dict[str, Any], *, dialog: bool = False) -> dict[str, Any] | None:
    """Меняет link ответа в уже собранном кадре PyMax.

    Args:
        payload: Тело MSG_SEND.
        dialog: Подставить chatId 0.

    Returns:
        Новый link или None, если это не ответ.
    """
    message = payload.get("message")
    if not isinstance(message, dict):
        return None
    link = message.get("link")
    if not isinstance(link, dict) or str(link.get("type")) != "REPLY":
        return None
    number = _as_int(link.get("messageId"))
    if number is None:
        return None
    shaped = outgoing_reply_link(number, dialog=dialog)
    message["link"] = shaped
    return shaped


def fallback_quote(author: str | None, snippet: str | None) -> str:
    """Строка «↩ автор: фрагмент», если настоящую связь сервер не принял.

    Args:
        author: Имя или пусто.
        snippet: Короткий текст или вид вложения.

    Returns:
        Одна строка без перевода.
    """
    name = " ".join(str(author or "").split())
    text = " ".join(str(snippet or "").split())
    if len(text) > 80:
        text = f"{text[:80]}…"
    if name and text:
        return f"↩ {name}: {text}"
    if text:
        return f"↩ {text}"
    if name:
        return f"↩ {name}"
    return "↩ сообщение"


def prepend_quote(text: str | None, quote: str) -> str:
    """Ставит цитату первой строкой.

    Args:
        text: Текст пользователя. Может быть пустым.
        quote: Строка цитаты.

    Returns:
        Текст для обычной отправки.
    """
    body = (text or "").strip()
    if not body:
        return quote
    if body == quote or body.startswith(f"{quote}\n"):
        return body
    return f"{quote}\n{body}"


def link_rejected(error: BaseException) -> bool:
    """Сервер не принял тело кадра, обычно из-за link.

    Args:
        error: Исключение PyMax.

    Returns:
        True, если это ошибка валидации payload.
    """
    if not isinstance(error, ApiError):
        return False
    code = str(error.error or "")
    if code == "proto.payload":
        return True
    message = str(error.message or "")
    return "Expected number" in message


def client_ready(client: object) -> bool:
    """Клиент уже вошёл и сокет открыт.

    У подделки без ``_app`` смотрим ``is_connected``. Если и его нет,
    считаем, что ждать некого.

    Args:
        client: Клиент PyMax или заглушка.

    Returns:
        True, если можно слать.
    """
    try:
        app = getattr(client, "_app", None)
    except RuntimeError:
        return False
    if app is not None:
        if not getattr(app, "started", False):
            return False
        connection = getattr(app, "connection", None)
        if connection is not None and not getattr(connection, "is_open", False):
            return False
        return True
    connected = getattr(client, "is_connected", None)
    if isinstance(connected, bool):
        return connected
    return True


async def wait_until_ready(client: object, timeout: float = _RECONNECT_WAIT_SECONDS) -> bool:
    """Ждёт, пока PyMax снова поднимет сессию после обрыва.

    ``started`` становится истинным до обработчика ``on_start``, так что
    ожидание под замком аккаунта не встаёт в тупик с догоном истории.

    Args:
        client: Клиент.
        timeout: Сколько секунд ждать.

    Returns:
        True, если клиент готов.
    """
    if client_ready(client):
        return True
    log.info("ReplyWire", "жду переподключение MAX")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        await asyncio.sleep(_RECONNECT_STEP_SECONDS)
        if client_ready(client):
            return True
    log.warning("ReplyWire", "переподключение MAX не дождались")
    return False


async def send_message_keeping_text(
    client: object,
    *,
    chat_id: int,
    text: str | None,
    reply_to: int | None,
    attachments: object | None,
    quote: str | None = None,
    quote_for: Callable[[], Awaitable[str | None]] | None = None,
) -> object:
    """Шлёт сообщение. Отказ связи не выбрасывает текст пользователя.

    Args:
        client: Клиент с send_message.
        chat_id: Куда.
        text: Текст или None, если только вложение.
        reply_to: id MAX или None.
        attachments: Вложения PyMax или None.
        quote: Уже собранная строка цитаты.
        quote_for: Достаёт цитату уже после переподключения.

    Returns:
        То, что вернул send_message.

    Raises:
        ApiError: Ошибка не про связь ответа.
        Exception: Повторная отправка тоже не удалась.
    """
    send = client.send_message
    try:
        return await send(
            chat_id,
            text=text,
            reply_to=reply_to,
            attachments=attachments,
        )
    except ApiError as error:
        if reply_to is None or not link_rejected(error):
            raise
        log.warning(
            "ReplyWire",
            "MAX не принял ответ",
            f"chat={chat_id}",
            f"reply_to={reply_to}",
            f"error={error.error}",
            f"detail={error.message}",
        )
    except (ConnectionError, TimeoutError, OSError) as error:
        if reply_to is None:
            raise
        log.warning(
            "ReplyWire",
            "соединение оборвалось на ответе",
            f"chat={chat_id}",
            f"reply_to={reply_to}",
            type(error).__name__,
        )
    await wait_until_ready(client)
    line = quote
    if line is None and quote_for is not None:
        try:
            line = await quote_for()
        except Exception as error:
            log.warning("ReplyWire", "цитату для запасной отправки не собрал", type(error).__name__)
            line = None
    body = prepend_quote(text, line or "↩ сообщение")
    log.info(
        "ReplyWire",
        "отправляю без связи, с цитатой",
        f"chat={chat_id}",
        f"reply_to={reply_to}",
    )
    return await send(chat_id, text=body, reply_to=None, attachments=attachments)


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
    """Пишет типы полей входящего ответа, без текста переписки.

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
    envelope = payload if isinstance(payload, dict) else {}
    chat_id = _typed(envelope["chatId"]) if "chatId" in envelope else "-"
    user_id = _typed(envelope["userId"]) if "userId" in envelope else "-"
    shaped = json.dumps(link_shape(link), ensure_ascii=False, default=str)
    log.info(
        "ReplyWire",
        "MAX reply inbound raw",
        f"opcode={code}",
        f"chatId={chat_id}",
        f"userId={user_id}",
        f"link={shaped}",
    )


def log_reply_result(opcode: int, echoed: str, body: str) -> None:
    """Пишет ответ opcode 64. Пустой link — предупреждение, без повторной отправки.

    Args:
        opcode: Код кадра.
        echoed: Форма link или строка null.
        body: Форма всего ответа, без текста переписки.
    """
    if echoed == "null":
        log.warning(
            "ReplyWire",
            "MAX выбросил связь ответа",
            f"opcode={opcode}",
            "link=null",
            f"body={body}",
        )
        return
    log.info(
        "ReplyWire",
        "MAX reply response",
        f"opcode={opcode}",
        f"link={echoed}",
        f"body={body}",
    )


def install_reply_wire() -> None:
    """Подменяет App.invoke один раз и правит link перед отправкой."""
    global _INSTALLED
    if _INSTALLED:
        return
    from pymax.app import App

    original = App.invoke

    async def invoke(self, opcode, payload, *args, **kwargs):
        try:
            code = int(opcode)
        except (TypeError, ValueError):
            code = -1
        link = None
        if code == 64 and isinstance(payload, dict):
            kind = _chat_kind(self, payload.get("chatId"))
            link = rewrite_reply_link(payload, dialog=_is_dialog(kind))
            if link is not None:
                shaped = json.dumps(link_shape(payload), ensure_ascii=False, default=str)
                log.info(
                    "ReplyWire",
                    "MAX reply outbound",
                    f"opcode={code}",
                    f"reply_to={link.get('messageId')}",
                    f"kind={kind}",
                    f"link={json.dumps(link_shape(link), ensure_ascii=False, default=str)}",
                    f"payload={shaped}",
                )
        response = await original(self, opcode, payload, *args, **kwargs)
        if link is not None:
            body = getattr(response, "payload", None)
            log_reply_result(code, _response_link(response), _typed(body))
        return response

    App.invoke = invoke
    _INSTALLED = True


def _as_int(value: object) -> int | None:
    """Целое из int или десятичной строки. bool не считается числом.

    Args:
        value: Поле кадра.

    Returns:
        int или None.
    """
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.lstrip("-").isdigit():
            return int(stripped)
    return None


def _typed(value: object) -> str:
    """Короткий тип поля для лога.

    Args:
        value: Значение.

    Returns:
        JSON без текста сообщения.
    """
    return json.dumps(link_shape(value), ensure_ascii=False, default=str)


def _is_dialog(kind: str) -> bool:
    """Тип чата — личный диалог.

    Args:
        kind: Строка из списка чатов.

    Returns:
        True для DIALOG.
    """
    return kind == "DIALOG" or kind.endswith(".DIALOG")


def _chat_kind(app: object, chat_id: object) -> str:
    """Тип чата из уже загруженного списка, чтобы в логе было видно DIALOG.

    Args:
        app: Приложение PyMax.
        chat_id: chatId кадра отправки, не поле link.

    Returns:
        DIALOG, CHAT, CHANNEL или «-».
    """
    if not isinstance(chat_id, int):
        return "-"
    for chat in getattr(app, "chats", None) or []:
        if getattr(chat, "id", None) != chat_id:
            continue
        raw = getattr(chat, "type", None)
        value = getattr(raw, "value", raw)
        return str(value or "-")
    return "-"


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
