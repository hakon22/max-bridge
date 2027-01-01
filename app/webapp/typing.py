"""Входящий набор текста MAX для Mini App.

PyMax 2.5.0 отдаёт событие ``Client.on_typing`` / ``TypingEvent``
(чат и пользователь). Метода клиента, который шлёт свой набор, в этой
версии нет: opcode MSG_TYPING в перечислении есть, вызова у Client нет.
"""

from app.delivery.bridge import _own_id, _person_name
from app.webapp.present import json_id


def typing_peer_name(client: object, user_id: int) -> str | None:
    """Имя того, кто печатает, из кэша клиента.

    Сеть не трогаем: событие частое, ждать get_users нельзя.

    Args:
        client: Клиент MAX.
        user_id: Кто набирает текст.

    Returns:
        Имя или None.
    """
    getter = getattr(client, "get_cached_user", None)
    user = None
    if getter is not None:
        try:
            user = getter(user_id)
        except Exception:
            user = None
    if user is None:
        for contact in list(getattr(client, "contacts", None) or []):
            if getattr(contact, "id", None) == user_id:
                user = contact
                break
    if user is None:
        return None
    return _person_name(user)


def present_typing(event: object, client: object) -> dict | None:
    """JSON события набора для сокета Mini App.

    Свой набор не шлём: шапка показывает чужой ввод.

    Args:
        event: TypingEvent PyMax.
        client: Клиент аккаунта.

    Returns:
        Поля type/chatId/userId/name или None, если событие своё или битое.
    """
    chat_id = json_id(getattr(event, "chat_id", None))
    user_id = json_id(getattr(event, "user_id", None))
    if chat_id is None or user_id is None:
        return None
    me = _own_id(client)
    if me is not None and str(me) == user_id:
        return None
    return {
        "type": "typing",
        "chatId": chat_id,
        "userId": user_id,
        "name": typing_peer_name(client, int(user_id)),
    }
