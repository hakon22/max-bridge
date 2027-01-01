"""Поиск по сохранённому тексту сообщений Mini App.

Регистр и ё/е не различаются. PyMax 2.5.0 не даёт клиентского метода
поиска сообщений, поэтому источник — своя таблица индекса.
"""

from app.catch_up import history_time_millis

SEARCH_PAGE_SIZE = 20
SEARCH_PAGE_MAX = 50
SEARCH_QUERY_MAX = 200
SEARCH_SCAN_PAGES = 25
SEARCH_SNIPPET_RADIUS = 42
SEARCH_ACCOUNT_CAP = 20_000
SEARCH_MAX_AGE_MS = 365 * 24 * 60 * 60 * 1000
SEARCH_AROUND_SIDE = 20


def fold_search(text: str) -> str:
    """Складывает строку для сравнения: регистр и ё как е.

    Args:
        text: Исходная строка.

    Returns:
        Нормализованная строка.
    """
    return text.casefold().replace("ё", "е")


def like_needle(query: str) -> str:
    """Готовит шаблон LIKE по уже сложенной строке.

    Args:
        query: Запрос пользователя.

    Returns:
        Шаблон с экранированными % и _.
    """
    folded = fold_search(query.strip())
    escaped = folded.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def snippet_of(text: str, query: str) -> str:
    """Короткий кусок вокруг первого совпадения.

    Args:
        text: Полный текст сообщения.
        query: Запрос пользователя.

    Returns:
        Фрагмент, возможно с многоточием по краям.
    """
    cleaned = " ".join(text.split())
    if not cleaned:
        return ""
    folded = fold_search(cleaned)
    needle = fold_search(query.strip())
    at = folded.find(needle) if needle else -1
    if at < 0:
        if len(cleaned) <= SEARCH_SNIPPET_RADIUS * 2:
            return cleaned
        return cleaned[: SEARCH_SNIPPET_RADIUS * 2].rstrip() + "…"
    start = max(0, at - SEARCH_SNIPPET_RADIUS)
    end = min(len(cleaned), at + len(needle) + SEARCH_SNIPPET_RADIUS)
    piece = cleaned[start:end].strip()
    if start > 0:
        piece = "…" + piece
    if end < len(cleaned):
        piece = piece + "…"
    return piece


def text_from_max_message(message: object) -> str:
    """Текст и подписи вложений одного сообщения MAX.

    Args:
        message: Сообщение PyMax.

    Returns:
        Строка для индекса. Пустая, если искать нечего.
    """
    from app.webapp.present import attachment_label, human_text

    parts: list[str] = []
    text = human_text(str(getattr(message, "text", None) or "")).strip()
    if text:
        parts.append(text)
    for attach in list(getattr(message, "attaches", None) or []):
        label = attachment_label(attach)
        if isinstance(label, str) and label.strip():
            parts.append(label.strip())
    return " ".join(parts)


def text_from_presented(item: dict) -> str:
    """Текст и имена вложений уже собранного JSON ленты.

    Args:
        item: Сообщение Mini App.

    Returns:
        Строка для индекса.
    """
    parts: list[str] = []
    text = str(item.get("text") or "").strip()
    if text:
        parts.append(text)
    for attach in list(item.get("attachments") or []):
        name = attach.get("name") if isinstance(attach, dict) else None
        if isinstance(name, str) and name.strip():
            parts.append(name.strip())
    forward = item.get("forward")
    if isinstance(forward, dict):
        nested = str(forward.get("text") or "").strip()
        if nested:
            parts.append(nested)
    return " ".join(parts)


def message_index_ids(
    message: object,
    chat_id: int | None = None,
) -> tuple[int, int] | None:
    """Чат и id сообщения MAX, если их можно прочитать.

    Args:
        message: Сообщение PyMax.
        chat_id: Чат, если в сообщении его нет.

    Returns:
        Пара chat_id, message_id или None.
    """
    raw_chat = getattr(message, "chat_id", None)
    if raw_chat is None:
        raw_chat = chat_id
    raw_id = getattr(message, "id", None)
    try:
        return int(raw_chat), int(raw_id)
    except (TypeError, ValueError):
        return None


def presented_index_ids(item: dict, chat_id: int) -> tuple[int, int] | None:
    """Чат и id уже собранного JSON ленты.

    Args:
        item: Сообщение Mini App.
        chat_id: Чат, если в JSON его нет.

    Returns:
        Пара chat_id, message_id или None.
    """
    raw_id = item.get("id")
    raw_chat = item.get("chatId") or chat_id
    try:
        return int(raw_chat), int(raw_id)
    except (TypeError, ValueError):
        return None


def index_row_from_max(message: object, chat_id: int | None = None) -> dict | None:
    """Строка индекса из сообщения MAX.

    Args:
        message: Сообщение PyMax.
        chat_id: Чат, если в сообщении его нет.

    Returns:
        Поля для записи или None, если нет id.
    """
    raw_chat = getattr(message, "chat_id", None)
    if raw_chat is None:
        raw_chat = chat_id
    raw_id = getattr(message, "id", None)
    try:
        max_chat_id = int(raw_chat)
        max_message_id = int(raw_id)
    except (TypeError, ValueError):
        return None
    text = text_from_max_message(message)
    if not text:
        return None
    raw_time = getattr(message, "time", 0) or 0
    try:
        sent_ms = history_time_millis(int(raw_time))
    except (TypeError, ValueError):
        sent_ms = 0
    return {
        "chat_id": max_chat_id,
        "message_id": max_message_id,
        "sent_ms": sent_ms,
        "text": text,
    }


def index_row_from_presented(item: dict, chat_id: int) -> dict | None:
    """Строка индекса из JSON ленты.

    Args:
        item: Сообщение Mini App.
        chat_id: Чат, если в JSON его нет.

    Returns:
        Поля для записи или None.
    """
    raw_id = item.get("id")
    raw_chat = item.get("chatId") or chat_id
    try:
        max_message_id = int(raw_id)
        max_chat_id = int(raw_chat)
    except (TypeError, ValueError):
        return None
    text = text_from_presented(item)
    if not text:
        return None
    try:
        sent_ms = int(item.get("time") or 0)
    except (TypeError, ValueError):
        sent_ms = 0
    return {
        "chat_id": max_chat_id,
        "message_id": max_message_id,
        "sent_ms": sent_ms,
        "text": text,
    }


def clamp_limit(limit: int | None) -> int:
    """Держит размер страницы в допустимых пределах.

    Args:
        limit: Запрошенный размер или None.

    Returns:
        Число строк на страницу.
    """
    if limit is None or limit <= 0:
        return SEARCH_PAGE_SIZE
    return min(limit, SEARCH_PAGE_MAX)


def retained_search_rows(
    rows: list[dict],
    *,
    now_ms: int,
    cap: int = SEARCH_ACCOUNT_CAP,
    max_age_ms: int = SEARCH_MAX_AGE_MS,
) -> list[dict]:
    """Оставляет свежие строки индекса в пределах потолка аккаунта.

    Сначала отбрасывает сообщения старше года, затем самые старые сверх потолка.

    Args:
        rows: Строки с sent_ms и message_id.
        now_ms: Текущее время, миллисекунды.
        cap: Сколько строк можно хранить у одного аккаунта.
        max_age_ms: Возраст, после которого строка больше не нужна.

    Returns:
        Строки, которые остаются в индексе.
    """
    cutoff = now_ms - max_age_ms
    fresh = [
        row
        for row in rows
        if int(row.get("sent_ms") or 0) <= 0 or int(row.get("sent_ms") or 0) >= cutoff
    ]
    fresh.sort(key=lambda row: (int(row.get("sent_ms") or 0), int(row.get("message_id") or 0)))
    if len(fresh) <= cap:
        return fresh
    return fresh[-cap:]
