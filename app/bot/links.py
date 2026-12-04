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
