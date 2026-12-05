"""Ссылки, которые бот показывает человеку."""


def private_command_reply(username: str | None) -> str:
    """Ответ на команду, которую написали в группе, хотя она только для лички.

    Args:
        username: username бота без собаки. Если его нет, ссылки не будет.

    Returns:
        Текст со ссылкой t.me, когда username известен.
    """
    if username:
        return f"Эта команда работает в личном чате с ботом: https://t.me/{username}"
    return "Эта команда работает в личном чате с ботом."


def fullscreen_direct_link(username: str | None) -> str | None:
    """Обычная ссылка t.me, которая открывает основное Mini App на весь экран.

    Её нельзя класть в web_app: туда принимается только прямой HTTPS-адрес страницы.

    Args:
        username: username бота без собаки.

    Returns:
        Ссылка или None, если username нет.
    """
    name = (username or "").strip().lstrip("@")
    if not name:
        return None
    return f"https://t.me/{name}?startapp=chats&mode=fullscreen"


def chat_app_link(username: str | None, chat_id: int) -> str | None:
    """Ссылка t.me, которая открывает один чат Mini App на весь экран.

    Args:
        username: username бота без собаки.
        chat_id: id чата MAX. В ссылку попадает десятичная строка.

    Returns:
        Ссылка или None, если username нет.
    """
    name = (username or "").strip().lstrip("@")
    if not name:
        return None
    return f"https://t.me/{name}?startapp=chat_{int(chat_id)}&mode=fullscreen"


def forum_topic_link(forum_chat_id: int, topic_id: int) -> str:
    """Ссылка на тему супергруппы.

    Args:
        forum_chat_id: id группы, обычно -100…
        topic_id: message_thread_id.

    Returns:
        https://t.me/c/…/…
    """
    raw = str(forum_chat_id)
    if raw.startswith("-100"):
        internal = raw[4:]
    else:
        internal = raw.lstrip("-")
    return f"https://t.me/c/{internal}/{topic_id}"
