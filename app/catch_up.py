"""Какие сообщения MAX надо дослать после простоя и как листать историю.

При первой привязке курсор ставится на текущий хвост, старое не шлётся.
Дальше досылается всё, что новее курсора: потолка по числу сообщений нет.
Курсор двигается только по непрерывной цепочке уже закрытых id, поэтому
обрыв на середине не перескакивает недоставленное.
"""

from dataclasses import dataclass

from app.constants import HISTORY_PAGE_SIZE


@dataclass(frozen=True)
class SyncItem:
    """Минимум, который нужен, чтобы решить, досылать ли сообщение."""

    message_id: int
    time: int
    sender_id: int | None


def select_missed_messages(
    messages: list[SyncItem],
    last_sync_message_id: int,
    own_sender_id: int | None,
) -> list[SyncItem]:
    """Оставляет чужие сообщения новее курсора, от старых к новым.

    Args:
        messages: Кусок истории, как его вернул MAX.
        last_sync_message_id: Последний id, который уже закрыт.
        own_sender_id: Наш id в MAX. Свои сообщения в Telegram не дублируем.

    Returns:
        Что дослать, по времени, а при равном времени по id.
    """
    fresh = [
        item
        for item in messages
        if item.message_id > last_sync_message_id and item.sender_id != own_sender_id
    ]
    fresh.sort(key=lambda item: (item.time, item.message_id))
    return fresh


def advanced_cursor(cursor: int, pending_ids: list[int], resolved_ids: set[int]) -> int:
    """Сдвигает курсор до последнего id, перед которым дырок уже нет.

    Сообщение с большим id, отправленное раньше более старого, курсор не
    перескакивает: после рестарта дырка снова попадёт в выборку.

    Args:
        cursor: Текущий last_sync_message_id.
        pending_ids: Id, которые надо закрыть. Порядок не важен.
        resolved_ids: Что уже доставлено или было доставлено раньше.

    Returns:
        Новый курсор, не меньше прежнего.
    """
    new_cursor = cursor
    for message_id in sorted(pending_ids):
        if message_id <= cursor:
            continue
        if message_id not in resolved_ids:
            break
        new_cursor = message_id
    return new_cursor


def history_time_millis(time_value: int) -> int:
    """Переводит время сообщения MAX в миллисекунды.

    PyMax иногда отдаёт секунды, иногда миллисекунды.

    Args:
        time_value: Поле time сообщения.

    Returns:
        Unix time в миллисекундах.
    """
    if time_value > 10_000_000_000:
        return time_value
    return time_value * 1000


def next_history_from_time(oldest_time: int, previous: int | None) -> int | None:
    """Следующая точка from_time, строго раньше предыдущей страницы.

    Args:
        oldest_time: Время самого старого сообщения на текущей странице.
        previous: from_time предыдущего запроса или None для первой страницы.

    Returns:
        Миллисекунды для следующего fetch_history или None, если листать уже некуда.
    """
    millis = history_time_millis(oldest_time)
    if previous is not None and millis >= previous:
        millis = previous - 1
    if millis <= 0:
        return None
    return millis


def page_reached_cursor(
    message_ids: list[int],
    last_sync: int,
    page_size: int = HISTORY_PAGE_SIZE,
) -> bool:
    """Страница уже дошла до курсора или история кончилась.

    Args:
        message_ids: Id сообщений на странице.
        last_sync: Курсор чата.
        page_size: Сколько просили у MAX. Неполная страница — конец истории.

    Returns:
        True, если дальше листать не нужно.
    """
    if len(message_ids) < page_size:
        return True
    if not message_ids:
        return True
    return min(message_ids) <= last_sync
