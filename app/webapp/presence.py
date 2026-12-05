"""Статус присутствия собеседника для Mini App.

PyMax 2.5: запрос Opcode.CONTACT_PRESENCE (35), push Opcode.NOTIF_PRESENCE (132).
Поля Presence: seen (unix, чаще миллисекунды), status (1 — в сети).
"""

from __future__ import annotations

from dataclasses import dataclass

from pymax.protocol import Opcode
from pymax.types.domain import Presence

from app.catch_up import history_time_millis
from app.delivery.bridge import _chat_type, _find_chat, _own_id, _participant_ids
from app.logging import log
from app.max_chats import _invoke
from app.webapp.present import json_id

_TAG = "Presence"
_ONLINE_STATUS = 1


@dataclass(frozen=True)
class PeerPresenceSnapshot:
    """Снимок присутствия одного человека."""

    user_id: int
    online: bool
    seen_ms: int | None
    hidden: bool


def dialog_peer_id(client: object, chat_id: int) -> int | None:
    """Собеседник личного диалога, не текущий аккаунт.

    Args:
        client: Клиент MAX.
        chat_id: id чата.

    Returns:
        id человека или None.
    """
    chat = _find_chat(client, chat_id)
    if chat is None or _chat_type(chat) != "DIALOG":
        return None
    me = _own_id(client)
    peers = _participant_ids(chat)
    if me is not None:
        peers.discard(me)
    if not peers:
        return None
    return next(iter(peers))


def normalize_seen_ms(raw: object) -> int | None:
    """Приводит seen к миллисекундам.

    Args:
        raw: Значение с сервера.

    Returns:
        Метка или None.
    """
    if raw is None:
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    return history_time_millis(value)


def snapshot_from_presence(user_id: int, presence: object) -> PeerPresenceSnapshot:
    """Читает модель или словарь Presence.

    Args:
        user_id: id человека.
        presence: Presence или dict.

    Returns:
        Снимок для API.
    """
    if isinstance(presence, dict):
        try:
            presence = Presence.model_validate(presence)
        except Exception:
            return PeerPresenceSnapshot(user_id=user_id, online=False, seen_ms=None, hidden=True)
    seen_ms = normalize_seen_ms(getattr(presence, "seen", None))
    status = getattr(presence, "status", None)
    online = status == _ONLINE_STATUS
    hidden = seen_ms is None and status is None
    return PeerPresenceSnapshot(
        user_id=user_id,
        online=online,
        seen_ms=seen_ms,
        hidden=hidden,
    )


def present_presence(chat_id: int, snapshot: PeerPresenceSnapshot) -> dict[str, object]:
    """JSON для HTTP и сокета.

    Args:
        chat_id: Чат диалога.
        snapshot: Снимок.

    Returns:
        Поля для фронтенда.
    """
    return {
        "chatId": json_id(chat_id) or "0",
        "userId": json_id(snapshot.user_id) or "0",
        "online": snapshot.online,
        "seenMs": snapshot.seen_ms,
        "hidden": snapshot.hidden,
    }


async def fetch_contact_presence(
    client: object,
    user_ids: list[int],
) -> dict[int, PeerPresenceSnapshot]:
    """Спрашивает Opcode.CONTACT_PRESENCE (35).

    Args:
        client: Клиент MAX.
        user_ids: Кого спросить.

    Returns:
        id → снимок.
    """
    invoke = _invoke(client)
    if invoke is None or not user_ids:
        return {}
    try:
        response = await invoke(Opcode.CONTACT_PRESENCE, {"contactIds": user_ids})
    except Exception as error:
        log.warning(_TAG, "CONTACT_PRESENCE не ответил", error)
        return {}
    payload = getattr(response, "payload", None)
    if not isinstance(payload, dict):
        return {}
    raw_map = payload.get("presence")
    if not isinstance(raw_map, dict):
        return {}
    found: dict[int, PeerPresenceSnapshot] = {}
    for key, value in raw_map.items():
        try:
            user_id = int(key)
        except (TypeError, ValueError):
            continue
        found[user_id] = snapshot_from_presence(user_id, value)
    for user_id in user_ids:
        if user_id not in found:
            found[user_id] = PeerPresenceSnapshot(
                user_id=user_id,
                online=False,
                seen_ms=None,
                hidden=True,
            )
    return found


def presence_from_event(event: object) -> PeerPresenceSnapshot | None:
    """Разбирает PresenceEvent PyMax.

    Args:
        event: Событие on_presence.

    Returns:
        Снимок или None.
    """
    user_id = getattr(event, "user_id", None)
    presence = getattr(event, "presence", None)
    if user_id is None or presence is None:
        return None
    try:
        peer_id = int(user_id)
    except (TypeError, ValueError):
        return None
    return snapshot_from_presence(peer_id, presence)


def affected_dialogs(client: object, user_ids: set[int]) -> list[object]:
    """Личные чаты с этими собеседниками.

    Args:
        client: Клиент.
        user_ids: Люди, чьё присутствие сменилось.

    Returns:
        Чаты DIALOG.
    """
    if not user_ids:
        return []
    found = []
    for chat in getattr(client, "chats", None) or []:
        if _chat_type(chat) != "DIALOG":
            continue
        peers = _participant_ids(chat)
        me = _own_id(client)
        if me is not None:
            peers.discard(me)
        if peers & user_ids:
            found.append(chat)
    return found
