"""Имена тем форума и чатов MAX. Тема Telegram не длиннее 128 символов."""

from app.constants import TOPIC_TITLE_LIMIT

# Служебный чат MAX так и подписан в клиенте. Не путать с «Чат <id>» для неизвестных.
MAX_SERVICE_TITLE = "MAX"
# Чат id 0 — «Избранное», не служебный диалог «Безопасность» и не «Чат 0».
# Ноль здесь настоящий id: его нельзя отбрасывать как пустое значение.
SAVED_CHAT_ID = 0
SAVED_MESSAGES_TITLE = "Избранное"
_SERVICE_MARKERS = frozenset({"OFFICIAL", "SERVICE"})
# Официальный собеседник служебного диалога. В списке чатов у него часто нет флагов.
_SERVICE_NAMES = frozenset({"безопасность"})


def topic_title(raw_title: str) -> str:
    """Делает имя темы из названия чата.

    Args:
        raw_title: Название чата MAX или запасной текст.

    Returns:
        Одна строка, не пустая и не длиннее лимита Telegram.
    """
    cleaned = " ".join(raw_title.split())
    if not cleaned:
        cleaned = "Чат"
    return cleaned[:TOPIC_TITLE_LIMIT]


def resolve_chat_title(
    title: str | None,
    fallback_name: str | None,
    chat_id: int,
    *,
    service: bool = False,
) -> str:
    """Выбирает подпись чата: своё имя, имя собеседника, «MAX» или номер.

    Args:
        title: Chat.title, у диалога часто пусто.
        fallback_name: Имя второго участника, если его удалось найти.
        chat_id: ID чата MAX, последний запасной вариант.
        service: Официальный служебный чат MAX. Без имени это «MAX», а не «Чат <id>».

    Returns:
        Готовое имя темы.
    """
    if chat_id == SAVED_CHAT_ID:
        return topic_title(SAVED_MESSAGES_TITLE)
    if title and title.strip() and not is_service_label(title):
        return topic_title(title)
    if service or is_service_label(title) or is_service_label(fallback_name):
        return topic_title(MAX_SERVICE_TITLE)
    if fallback_name and fallback_name.strip():
        return topic_title(fallback_name)
    return topic_title(f"Чат {chat_id}")


def is_max_service_chat(
    chat_id: int,
    chat_type: str | None,
    options: object,
    peer_options: object = None,
    *,
    other_participants: int | None = None,
    peer_name: str | None = None,
) -> bool:
    """Отличает служебный чат MAX от просто безымянного.

    Диалог без второго участника, чат с флагом OFFICIAL или SERVICE и личный
    диалог со служебным собеседником. Чат id 0 — это «Избранное», не служебный.
    Чат, у которого второй участник есть, но имени нет, сюда не входит.

    Args:
        chat_id: ID чата MAX. 0 — «Избранное», сюда не относится.
        chat_type: DIALOG, CHAT, CHANNEL или None.
        options: Chat.options: словарь флагов, список или None.
        peer_options: User.options второго участника диалога.
        other_participants: Сколько участников кроме текущего аккаунта.
            0 — диалог с самим собой. None — не смотреть на это.
        peer_name: Имя второго участника. «Безопасность» — служебный аккаунт MAX.

    Returns:
        True, если тему без имени надо назвать MAX.
    """
    if chat_id == SAVED_CHAT_ID:
        return False
    if is_service_label(peer_name):
        return True
    if _marked_service(options):
        return True
    if chat_type == "DIALOG" and _marked_service(peer_options):
        return True
    if chat_type == "DIALOG" and other_participants == 0:
        return True
    return False


def is_service_label(name: str | None) -> bool:
    """Совпадает ли подпись с официальным аккаунтом «Безопасность».

    Args:
        name: Имя чата или собеседника.

    Returns:
        True для этого служебного имени.
    """
    if not name:
        return False
    return " ".join(name.split()).casefold() in _SERVICE_NAMES


def _marked_service(options: object) -> bool:
    """Есть ли у объекта флаг официального или служебного чата.

    Args:
        options: Словарь флагов, список строк или что-то другое.

    Returns:
        True, если встретился OFFICIAL или SERVICE.
    """
    if isinstance(options, dict):
        return any(
            str(key).upper() in _SERVICE_MARKERS and bool(value) for key, value in options.items()
        )
    if isinstance(options, (list, tuple, set)):
        return any(str(item).upper() in _SERVICE_MARKERS for item in options)
    return False
