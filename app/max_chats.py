"""Полный список чатов MAX.

``client.chats`` после входа — это ответ LOGIN. У мобильного клиента в запрос
не кладётся chatsCount, а сохранённый chatsSync на следующих стартах просит
только изменения. Поэтому в логе PyMax бывает ``chats=1`` (служебный чат),
хотя в MAX есть и другие диалоги, в том числе непрочитанные из папки «Новые».

Полный список — opcode CHATS_LIST (53): страницы по marker, пока они не
кончатся. Папки (opcode 272) сами чаты не присылают, но в ``include`` лежат
id, которых могло не быть на странице. Их добираем точечно, без запроса id 0:
ноль в CHAT_INFO означает «все чаты», а не служебный диалог.
"""

import time

from pymax.exceptions import ApiError, PyMaxError
from pymax.protocol import Opcode
from pymax.types.domain import Chat

from app.constants import CHAT_LIST_MAX_PAGES, CHAT_LIST_PAGE_SIZE
from app.logging import log

_TAG = "MaxChats"


async def load_account_chats(client: object) -> list:
    """Собирает чаты аккаунта: login, страницы списка и include папок.

    Args:
        client: Уже вошедший клиент PyMax.

    Returns:
        Чаты без дублей по id. При сбое запроса остаётся то, что уже собрано.
    """
    by_id: dict[int, object] = {}
    for chat in list(getattr(client, "chats", None) or []):
        _put(by_id, chat)

    try:
        for chat in await _page_chats(client):
            _put(by_id, chat)
    except Exception as error:
        log.error(_TAG, "список чатов не долистался", error)

    try:
        for chat in await _chats_from_folders(client, set(by_id)):
            _put(by_id, chat)
    except Exception as error:
        log.error(_TAG, "чаты из папок не добрались", error)

    _remember(client, list(by_id.values()))
    return list(by_id.values())


async def chat_for_incoming(client: object, chat_id: int | None) -> object | None:
    """Чат входящего сообщения. Если его не было в списке, спрашивает MAX.

    Тема создаётся и без карточки чата. Запрос нужен, чтобы имя собеседника
    попало в тему, а не «Чат <id>». id 0 — «Избранное» и одновременно
    признак «все чаты» в CHAT_INFO, поэтому его не запрашивают отдельно.

    Args:
        client: Клиент MAX.
        chat_id: Чат сообщения.

    Returns:
        Чат или None.
    """
    if chat_id is None:
        return None
    found = _find(client, chat_id)
    if found is not None or chat_id == 0:
        return found
    getter = getattr(client, "get_chat", None)
    if getter is None:
        return None
    try:
        chat = await getter(chat_id)
    except (ApiError, PyMaxError) as error:
        log.warning(_TAG, "чат входящего сообщения не найден", f"chat={chat_id}", str(error))
        return None
    except Exception as error:
        log.warning(_TAG, "чат входящего сообщения не прочитался", f"chat={chat_id}", str(error))
        return None
    if chat is not None:
        _remember(client, [chat])
    return chat


async def _page_chats(client: object) -> list:
    """Листает CHATS_LIST, пока страница короче запрошенной или marker встал.

    Args:
        client: Клиент с invoke или fetch_chats.

    Returns:
        Чаты со всех страниц.
    """
    invoke = _invoke(client)
    if invoke is None:
        return await _page_via_fetch(client)
    try:
        return await _page_via_invoke(invoke)
    except Exception as error:
        log.error(_TAG, "CHATS_LIST не принял count, листаю fetch_chats", error)
        return await _page_via_fetch(client)


async def _page_via_invoke(invoke) -> list:
    """Страницы CHATS_LIST с count и marker из ответа.

    Короткая страница значит, что сервер отдал меньше, чем просили: это конец.

    Args:
        invoke: Метод отправки opcode.

    Returns:
        Чаты со всех страниц.
    """
    marker = int(time.time() * 1000)
    found: dict[int, object] = {}
    for _ in range(CHAT_LIST_MAX_PAGES):
        if marker <= 0:
            break
        response = await invoke(
            Opcode.CHATS_LIST,
            {"count": CHAT_LIST_PAGE_SIZE, "marker": marker},
        )
        payload = response.payload if isinstance(getattr(response, "payload", None), dict) else {}
        page = [_as_chat(item) for item in payload.get("chats") or []]
        page = [chat for chat in page if chat is not None]
        for chat in page:
            _put(found, chat)
        if len(page) < CHAT_LIST_PAGE_SIZE:
            break
        nxt = _next_marker(payload.get("marker"), page, marker)
        if nxt is None:
            break
        marker = nxt
    return list(found.values())


async def _page_via_fetch(client: object) -> list:
    """Запасной обход, если у клиента нет invoke: fetch_chats и время самого старого.

    Args:
        client: Клиент PyMax.

    Returns:
        Чаты со страниц. Пусто, если метода нет: останется список login.
    """
    fetch = getattr(client, "fetch_chats", None)
    if fetch is None:
        return []
    marker = int(time.time() * 1000)
    found: dict[int, object] = {}
    for _ in range(CHAT_LIST_MAX_PAGES):
        if marker <= 0:
            break
        page = list(await fetch(marker) or [])
        before = len(found)
        for chat in page:
            _put(found, chat)
        if not page or len(found) == before:
            break
        nxt = _next_marker(None, page, marker)
        if nxt is None:
            break
        marker = nxt
    return list(found.values())


async def _chats_from_folders(client: object, known: set[int]) -> list:
    """Достаёт чаты, которые папка перечисляет в include, но списка ещё нет.

    Args:
        client: Клиент с get_folders и get_chats.
        known: id, которые уже есть.

    Returns:
        Недостающие чаты. Системные папки без include ничего не добавляют.
    """
    getter = getattr(client, "get_folders", None)
    if getter is None:
        return []
    listing = await getter(0)
    missing: list[int] = []
    seen: set[int] = set()
    for folder in getattr(listing, "folders", None) or []:
        for chat_id in getattr(folder, "include", None) or []:
            try:
                chat_id = int(chat_id)
            except (TypeError, ValueError):
                continue
            if chat_id == 0 or chat_id in known or chat_id in seen:
                continue
            seen.add(chat_id)
            missing.append(chat_id)
    if not missing:
        return []
    fetch = getattr(client, "get_chats", None)
    if fetch is None:
        return []
    loaded: list[object] = []
    for start in range(0, len(missing), CHAT_LIST_PAGE_SIZE):
        chunk = missing[start : start + CHAT_LIST_PAGE_SIZE]
        loaded.extend(list(await fetch(chunk) or []))
    return loaded


def _invoke(client: object):
    """invoke клиента, если рантайм PyMax уже поднят.

    Args:
        client: Клиент.

    Returns:
        Корутина invoke или None.
    """
    app = getattr(client, "_app", None)
    invoke = getattr(app, "invoke", None)
    if invoke is not None:
        return invoke
    return getattr(client, "invoke", None)


def _as_chat(item: object) -> Chat | None:
    """Превращает элемент ответа в Chat. Битый элемент пропускается.

    Args:
        item: Словарь payload или уже модель.

    Returns:
        Chat или None.
    """
    if isinstance(item, Chat):
        return item
    if not isinstance(item, dict):
        return None
    try:
        return Chat.model_validate(item)
    except Exception as first_error:
        repaired = _repair_list_payload(item)
        if repaired is None:
            log.error(_TAG, "чат из списка не разобрался", _chat_hint(item), first_error)
            return None
        try:
            chat = Chat.model_validate(repaired)
        except Exception as error:
            log.error(_TAG, "чат из списка не разобрался", _chat_hint(item), error)
            return None
        log.info(_TAG, "у чата из списка короткое lastMessage", f"chat={chat.id}")
        return chat


def _repair_list_payload(item: dict) -> dict | None:
    """Убирает укороченное lastMessage, из-за которого PyMax отклоняет весь чат.

    В CHATS_LIST у последнего сообщения часто нет id и type. Модель Message
    без них не собирается, и чат пропадал из импорта целиком.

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


def _chat_hint(item: dict) -> str:
    """Короткий id для лога, без текста сообщения.

    Args:
        item: Сырой чат.

    Returns:
        chat=<id> или chat=?.
    """
    chat_id = item.get("id")
    return f"chat={chat_id}" if chat_id is not None else "chat=?"


def _next_marker(raw: object, page: list, current: int) -> int | None:
    """Следующий marker: из ответа или время самого старого чата страницы.

    Args:
        raw: Поле marker ответа.
        page: Чаты страницы.
        current: Marker, с которым страницу просили.

    Returns:
        Строго меньший положительный marker или None, если листать некуда.
    """
    marker = _as_int(raw)
    if marker is None:
        times = [value for value in (_event_time(chat) for chat in page) if value > 0]
        marker = min(times) if times else None
    if marker is None or marker <= 0 or marker >= current:
        return None
    return marker


def _event_time(chat: object) -> int:
    """Время последнего события чата. Им CHATS_LIST режет страницы.

    Args:
        chat: Чат.

    Returns:
        Миллисекунды или 0.
    """
    return _as_int(getattr(chat, "last_event_time", None)) or 0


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


def _put(by_id: dict[int, object], chat: object) -> None:
    """Кладёт чат в словарь по id.

    Args:
        by_id: Уже собранные чаты.
        chat: Новый чат.
    """
    chat_id = _as_int(getattr(chat, "id", None))
    if chat_id is None:
        return
    by_id[chat_id] = chat


def _find(client: object, chat_id: int) -> object | None:
    """Ищет чат в том, что уже лежит на клиенте.

    Args:
        client: Клиент.
        chat_id: id.

    Returns:
        Чат или None.
    """
    for chat in getattr(client, "chats", None) or []:
        if getattr(chat, "id", None) == chat_id:
            return chat
    return None


def _remember(client: object, chats: list) -> None:
    """Дописывает чаты в client.chats, чтобы живые сообщения их находили.

    Args:
        client: Клиент.
        chats: Что запомнить.
    """
    current = getattr(client, "chats", None)
    if current is None:
        app = getattr(client, "_app", None)
        if app is None:
            return
        if getattr(app, "chats", None) is None:
            app.chats = []
        current = app.chats
    if current is None:
        return
    index = {getattr(chat, "id", None): position for position, chat in enumerate(current)}
    for chat in chats:
        chat_id = getattr(chat, "id", None)
        if chat_id in index:
            current[index[chat_id]] = chat
            continue
        current.append(chat)
        index[chat_id] = len(current) - 1
