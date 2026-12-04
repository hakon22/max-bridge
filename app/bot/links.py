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


def fullscreen_launch_url(page_url: str, username: str | None) -> str:
    """Адрес, которым кнопка меню и /app открывают Mini App на весь экран.

    mode=fullscreen понимает ссылка t.me на основное приложение.
    У описания WebApp нет такого поля, поэтому без username остаётся
    прямой HTTPS-адрес, а полный экран запрашивает уже страница.

    Args:
        page_url: TELEGRAM_WEB_APP_URL.
        username: username бота без собаки.

    Returns:
        t.me с mode=fullscreen или исходный адрес.
    """
    name = (username or "").strip().lstrip("@")
    page = page_url.strip()
    if not name:
        return page
    return f"https://t.me/{name}?startapp=chats&mode=fullscreen"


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
