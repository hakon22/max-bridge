"""Реакции MAX в JSON Mini App и вызовы PyMax."""

from __future__ import annotations

from pymax.protocol.enums import Opcode
from pymax.types.domain.message import ReactionCounter, ReactionInfo

from app.logging import log
from app.max_runtime.max_resilience import (
    run_idempotent_max_read,
    wait_max_session_before_send,
)

_TAG = "Bridge"

# Набор по умолчанию, если сервер не ответил на Opcode 258.
DEFAULT_ALLOWED_REACTIONS: tuple[str, ...] = (
    "👍",
    "❤️",
    "🔥",
    "🥰",
    "👏",
    "😁",
    "😮",
    "😢",
    "🙏",
    "🤔",
    "🤯",
    "🎉",
)


def present_reactions(reaction_info: object | None) -> dict:
    """Счётчики и своя реакция для JSON сообщения.

    Args:
        reaction_info: ReactionInfo PyMax или похожий объект.

    Returns:
        chips и mine.
    """
    if reaction_info is None:
        return {"chips": [], "mine": None}
    counters = getattr(reaction_info, "counters", None) or []
    chips: list[dict] = []
    for item in counters:
        emoji = _reaction_id(item)
        count = getattr(item, "count", None)
        if not emoji:
            continue
        try:
            total = int(count)
        except (TypeError, ValueError):
            total = 0
        if total <= 0:
            continue
        row: dict = {"emoji": emoji, "count": total}
        users = _chip_user_ids(item)
        if users:
            row["userIds"] = users
        chips.append(row)
    mine = getattr(reaction_info, "your_reaction", None)
    if mine is not None and not str(mine).strip():
        mine = None
    elif mine is not None:
        mine = str(mine)
    return {"chips": chips, "mine": mine}


def present_reaction_event(event: object) -> dict:
    """Событие сокета reaction из ReactionUpdateEvent.

    Args:
        event: ReactionUpdateEvent PyMax.

    Returns:
        JSON для Mini App.
    """
    counters = getattr(event, "counters", None)
    info = ReactionInfo(
        total_count=int(getattr(event, "total_count", 0) or 0),
        counters=list(counters or []),
        your_reaction=getattr(event, "your_reaction", None),
    )
    return {
        "chatId": _json_id(getattr(event, "chat_id", None)),
        "messageId": _json_id(getattr(event, "message_id", None)),
        "reactions": present_reactions(info),
    }


_REACTIONS_CHUNK = 100


async def hydrate_message_reactions(
    client: object,
    chat_id: int,
    messages: list,
) -> None:
    """Подмешивает reaction_info из Opcode.MSG_GET_REACTIONS (180).

    История MAX часто приходит без counters в теле сообщения; без отдельного
    запроса после перезагрузки Mini App реакции пустые.

    Args:
        client: Клиент PyMax.
        chat_id: Чат страницы.
        messages: Сообщения той же страницы, мутируются на месте.
    """
    getter = getattr(client, "get_reactions", None)
    if getter is None or not messages:
        return
    need: list[int] = []
    for message in messages:
        raw_id = getattr(message, "id", None)
        try:
            need.append(int(raw_id))
        except (TypeError, ValueError):
            continue
    if not need:
        return
    for offset in range(0, len(need), _REACTIONS_CHUNK):
        chunk = need[offset : offset + _REACTIONS_CHUNK]
        try:
            batch = await run_idempotent_max_read(
                client,
                lambda: getter(chat_id, chunk),
            )
        except Exception as error:
            log.warning(_TAG, "реакции истории не прочитались", error)
            return
        if not batch:
            continue
        for message in messages:
            raw_id = getattr(message, "id", None)
            try:
                message_id = int(raw_id)
            except (TypeError, ValueError):
                continue
            info = batch.get(str(message_id))
            if info is None:
                info = batch.get(message_id)
            if info is None:
                continue
            try:
                message.reaction_info = info
            except Exception:
                pass


async def allowed_reactions(client: object, chat_id: int) -> list[str]:
    """Список emoji, разрешённых MAX в этом чате.

    Args:
        client: Клиент PyMax.
        chat_id: Чат MAX.

    Returns:
        Строки emoji или id реакции.
    """
    parsed = await _fetch_allowed(client, chat_id)
    if parsed:
        return parsed
    return list(DEFAULT_ALLOWED_REACTIONS)


async def toggle_reaction(
    client: object,
    chat_id: int,
    message_id: int,
    emoji: str | None,
    *,
    current_mine: str | None = None,
) -> dict | None:
    """Ставит, меняет или снимает реакцию через Opcode 178 / 179.

    Args:
        client: Клиент PyMax.
        chat_id: Чат.
        message_id: Сообщение.
        emoji: Выбранная реакция или None, чтобы снять.
        current_mine: Уже известная своя реакция для выбора remove.

    Returns:
        present_reactions после ответа сервера или None.
    """
    add = getattr(client, "add_reaction", None)
    remove = getattr(client, "remove_reaction", None)
    if add is None or remove is None:
        return None
    if not await wait_max_session_before_send(client):
        log.warning(_TAG, "реакция не отправлена: MAX не на связи")
        return None
    cleaned = (emoji or "").strip()
    if cleaned and current_mine == cleaned:
        info = await remove(chat_id=chat_id, message_id=message_id)
        return present_reactions(info)
    if cleaned and current_mine and current_mine != cleaned:
        await remove(chat_id=chat_id, message_id=message_id)
    if not cleaned:
        if current_mine:
            info = await remove(chat_id=chat_id, message_id=message_id)
            return present_reactions(info)
        return present_reactions(None)
    info = await add(chat_id=chat_id, message_id=message_id, reaction=cleaned)
    return present_reactions(info)


async def _fetch_allowed(client: object, chat_id: int) -> list[str]:
    """Читает Opcode.REACTIONS_SETTINGS_GET_BY_CHAT_ID (258).

    Args:
        client: Клиент PyMax.
        chat_id: Чат.

    Returns:
        Список реакций или пустой, если разобрать не удалось.
    """
    app = getattr(client, "_app", None)
    if app is None:
        return []
    invoke = getattr(app, "invoke", None)
    if invoke is None:
        return []
    try:
        frame = await run_idempotent_max_read(
            client,
            lambda: invoke(
                Opcode.REACTIONS_SETTINGS_GET_BY_CHAT_ID,
                {"chatId": chat_id},
            ),
        )
    except Exception as error:
        log.warning(_TAG, "разрешённые реакции не прочитались", error)
        return []
    payload = getattr(frame, "payload", None) or {}
    return _parse_allowed_payload(payload)


def _parse_allowed_payload(payload: dict) -> list[str]:
    """Достаёт emoji из разных форм ответа MAX.

    Args:
        payload: Тело кадра 258.

    Returns:
        Уникальный список в порядке сервера.
    """
    found: list[str] = []
    seen: set[str] = set()
    for key in (
        "reactions",
        "availableReactions",
        "allowedReactions",
        "items",
        "reactionIds",
    ):
        block = payload.get(key)
        if block is None and isinstance(payload.get("reactionsSettings"), dict):
            block = payload["reactionsSettings"].get(key)
        _collect_reaction_ids(block, found, seen)
    settings = payload.get("reactionsSettings")
    if isinstance(settings, dict):
        for key in ("reactions", "availableReactions", "allowedReactions", "items"):
            _collect_reaction_ids(settings.get(key), found, seen)
    return found


def _collect_reaction_ids(block: object, found: list[str], seen: set[str]) -> None:
    """Добавляет id из списка или словаря.

    Args:
        block: Элемент payload.
        found: Накопитель порядка.
        seen: Уже добавленные id.
    """
    if block is None:
        return
    if isinstance(block, list):
        for item in block:
            text = _reaction_id(item)
            if text and text not in seen:
                seen.add(text)
                found.append(text)
        return
    if isinstance(block, dict):
        for key in ("id", "reaction", "emoji"):
            value = block.get(key)
            if isinstance(value, str) and value.strip():
                text = value.strip()
                if text not in seen:
                    seen.add(text)
                    found.append(text)
                return


def _json_id(raw: object) -> str | None:
    """Десятичная строка id MAX без импорта present.

    Args:
        raw: id из события.

    Returns:
        Строка цифр или None.
    """
    try:
        if raw is None:
            return None
        return str(int(raw))
    except (TypeError, ValueError):
        return None


def _chip_user_ids(item: object) -> list[str]:
    """Id реагировавших, если MAX их прислал в счётчике.

    Args:
        item: ReactionCounter или dict.

    Returns:
        Уникальные id строкой.
    """
    found: list[str] = []
    seen: set[str] = set()
    blocks: list[object] = []
    extra = getattr(item, "model_extra", None)
    if isinstance(extra, dict):
        blocks.append(extra)
    if isinstance(item, dict):
        blocks.append(item)
    for block in blocks:
        for key in ("userIds", "user_ids", "users", "reactors"):
            raw = block.get(key) if isinstance(block, dict) else None
            _collect_user_ids(raw, found, seen)
    if isinstance(item, dict):
        return found
    for key in ("user_ids", "userIds", "users", "reactors"):
        raw = getattr(item, key, None)
        _collect_user_ids(raw, found, seen)
    return found


def _collect_user_ids(raw: object, found: list[str], seen: set[str]) -> None:
    """Добавляет id пользователей из списка или словарей.

    Args:
        raw: Поле из payload MAX.
        found: Накопитель порядка.
        seen: Уже добавленные id.
    """
    if raw is None:
        return
    if not isinstance(raw, list):
        return
    for entry in raw:
        user_id: object | None = None
        if isinstance(entry, dict):
            user_id = entry.get("userId") or entry.get("user_id") or entry.get("id")
        else:
            user_id = entry
        try:
            if user_id is None:
                continue
            text = str(int(user_id))
        except (TypeError, ValueError):
            continue
        if text in seen:
            continue
        seen.add(text)
        found.append(text)


def _reaction_id(item: object) -> str | None:
    """Id реакции из счётчика или сырого dict.

    Args:
        item: ReactionCounter или dict.

    Returns:
        Строка или None.
    """
    if isinstance(item, ReactionCounter):
        raw = item.reaction
    elif isinstance(item, dict):
        raw = item.get("reaction") or item.get("id") or item.get("emoji")
    else:
        raw = getattr(item, "reaction", None) or getattr(item, "id", None)
    if raw is None:
        return None
    text = str(raw).strip()
    return text or None
