"""Исходящий ответ MAX и запасной текст, если сервер связь не принял.

PyMax 2.5.0 и замеренный кадр max-cli кладут link внутрь ``message``:
``{type: REPLY, messageId: int}``, без chatId. Ответ сервера потом читается как
``{type, chatId, message}``: вложенное сообщение и chatId дописывает сервер.
Строковый messageId на коротком тексте даёт ``Expected number at 96``: это байт
внутри десятичной записи id, а не другое поле. chatId 0 и id диалога сервер
принимает в кадр, но связь выбрасывает (``link=null``).

Какой кадр уйдёт, задаёт ``MAX_REPLY_LINK_VARIANT`` (перезапуск ``make api``):

* ``native`` — кадр PyMax как есть, без подмены. Это значение по умолчанию.
* ``no_chat`` — ``{type: REPLY, messageId: int}`` внутри message.
* ``chat0`` — то же плюс ``chatId: 0``.
* ``chat_dialog`` — ``chatId`` равен id чата из кадра.
* ``top`` — link в корне кадра, не внутри message.
* ``msgid_str`` — messageId строкой. Рвёт сокет, оставлено чтобы сверить ошибку.

Если кадр не приняли и сокет оборвался, текст не теряется: после переподключения
уходит обычное сообщение с первой строкой «↩ автор: фрагмент». Уже принятое
сообщение с пустым link второй раз не шлём.

Текст переписки в лог не пишется: ключ остаётся, значение — ``<redacted len=N>``.
Строки для сверки: ``MAX reply outbound``, ``MAX reply response``,
``MAX выбросил связь ответа``, ``MAX reply inbound raw``.
"""

import asyncio
import json
import os
import time
from collections.abc import Awaitable, Callable
from typing import Any

from pymax.exceptions import ApiError

from app.logging import log
from app.max_runtime.max_resilience import wait_max_session_before_send

_INSTALLED = False
_REDACT_KEYS = {"text", "localizedMessage"}
_VARIANTS = frozenset({"native", "no_chat", "chat0", "chat_dialog", "top", "msgid_str"})
_RECONNECT_WAIT_SECONDS = 20.0
_RECONNECT_STEP_SECONDS = 0.2
_VARIANT_WARNED = False


def reply_link_variant() -> str:
    """Имя кадра ответа из окружения. Пустое и неизвестное — native.

    Сначала смотрит переменную процесса, затем настройки из .env.

    Returns:
        Одно из известных имён.
    """
    global _VARIANT_WARNED
    raw = os.environ.get("MAX_REPLY_LINK_VARIANT")
    if raw is None or not str(raw).strip():
        try:
            from app.config import get_settings

            raw = get_settings().max_reply_link_variant
        except Exception:
            raw = "native"
    name = str(raw or "native").strip().lower()
    if name in _VARIANTS:
        return name
    if not _VARIANT_WARNED:
        _VARIANT_WARNED = True
        log.warning("ReplyWire", "неизвестный MAX_REPLY_LINK_VARIANT", name, "беру native")
    return "native"


def apply_reply_variant(payload: dict[str, Any], variant: str) -> dict[str, Any] | None:
    """Подменяет link ответа. native оставляет кадр PyMax нетронутым.

    Args:
        payload: Тело MSG_SEND.
        variant: Имя из MAX_REPLY_LINK_VARIANT.

    Returns:
        link, который уйдёт в кадр, или None, если это не ответ.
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
    if variant == "native":
        return link
    if variant == "msgid_str":
        shaped: dict[str, Any] = {"type": "REPLY", "messageId": str(number)}
    elif variant == "chat0":
        shaped = {"type": "REPLY", "messageId": int(number), "chatId": 0}
    elif variant == "chat_dialog":
        shaped = {"type": "REPLY", "messageId": int(number)}
        chat_id = _as_int(payload.get("chatId"))
        if chat_id is not None:
            shaped["chatId"] = chat_id
    else:
        shaped = {"type": "REPLY", "messageId": int(number)}
    if variant == "top":
        message.pop("link", None)
        payload["link"] = shaped
        return shaped
    message["link"] = shaped
    payload.pop("link", None)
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
    """Шлёт сообщение. Сначала ждёт сессию, затем отправляет один раз.

    Обрыв после ухода кадра не повторяется: иначе в MAX мог бы появиться дубль.
    Отказ связи ответа не выбрасывает текст пользователя.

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
    if not await wait_max_session_before_send(client):
        raise ConnectionError("MAX session not ready")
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
    """Форма кадра: ключи на месте, текст заменён на длину.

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
            if name in _REDACT_KEYS:
                length = len(item) if hasattr(item, "__len__") else 0
                shaped[name] = f"<redacted len={length}>"
                continue
            if name in {"attaches", "attachments"} and isinstance(item, list):
                shaped[name] = [_attach_type(piece) for piece in item[:6]]
                continue
            shaped[name] = link_shape(item, depth + 1)
        return shaped
    if isinstance(value, list):
        return [link_shape(item, depth + 1) for item in value[:8]]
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
            variant = reply_link_variant()
            kind = _chat_kind(self, payload.get("chatId"))
            link = apply_reply_variant(payload, variant)
            if link is not None:
                shaped = json.dumps(link_shape(payload), ensure_ascii=False, default=str)
                placed = "top" if "link" in payload and variant == "top" else "message"
                log.info(
                    "ReplyWire",
                    "MAX reply outbound",
                    f"opcode={code}",
                    f"variant={variant}",
                    f"reply_to={link.get('messageId')}",
                    f"kind={kind}",
                    f"place={placed}",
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


def message_from_notice(frame: object) -> object | None:
    """Достаёт новое сообщение из сырого кадра 128.

    Типизированный ``on_message`` срабатывает только на cmd=REQUEST. Кадр с
    другим cmd или вложенным ``message`` всё равно надо положить в тему.

    Args:
        frame: Кадр PyMax.

    Returns:
        Сообщение или None, если это не новое сообщение.
    """
    opcode = getattr(frame, "opcode", None)
    try:
        code = int(opcode)
    except (TypeError, ValueError):
        return None
    if code != 128:
        return None
    payload = getattr(frame, "payload", None)
    if not isinstance(payload, dict):
        return None
    from pymax.types.domain import Message

    try:
        message = Message.model_validate(payload)
    except Exception:
        return None
    status = getattr(message, "status", None)
    label = str(getattr(status, "value", status) or "")
    if label in {"EDITED", "REMOVED"}:
        return None
    if message.chat_id is None:
        return None
    return message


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
