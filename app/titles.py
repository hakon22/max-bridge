"""Имена тем форума и чатов MAX. Тема Telegram не длиннее 128 символов."""

from app.constants import TOPIC_TITLE_LIMIT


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


def resolve_chat_title(title: str | None, fallback_name: str | None, chat_id: int) -> str:
    """Выбирает подпись чата: своё имя, имя собеседника или номер.

    Args:
        title: Chat.title, у диалога часто пусто.
        fallback_name: Имя второго участника, если его удалось найти.
        chat_id: ID чата MAX, последний запасной вариант.

    Returns:
        Готовое имя темы.
    """
    if title and title.strip():
        return topic_title(title)
    if fallback_name and fallback_name.strip():
        return topic_title(fallback_name)
    return topic_title(f"Чат {chat_id}")
