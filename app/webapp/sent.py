"""Свои сообщения, которые сессия только что отправила.

MAX не присылает opcode 128 обратно той сессии, которая отправила сообщение.
Ответ opcode 64 поэтому держится здесь, пока история MAX его не вернёт,
и им же обновляется последнее сообщение чата для списка.
Текст живёт только в памяти процесса: в базу переписка не пишется.
"""

from app.webapp.present import _message_time

_CAP = 100


class SentLog:
    """Последние свои отправки одного процесса, по аккаунту и чату."""

    def __init__(self) -> None:
        """Пустой журнал."""
        self._items: dict[tuple[int, int, int], object] = {}
        self._order: dict[tuple[int, int], list[int]] = {}

    def remember(self, account_id: int, message: object) -> None:
        """Кладёт или заменяет сообщение. Старые сверх лимита выбрасывает.

        Args:
            account_id: max_account.id.
            message: Ответ opcode 64. Нужны id и chat_id.
        """
        chat_id = as_int(getattr(message, "chat_id", None))
        message_id = as_int(getattr(message, "id", None))
        if chat_id is None or message_id is None:
            return
        key = (account_id, chat_id, message_id)
        self._items[key] = message
        order_key = (account_id, chat_id)
        order = self._order.setdefault(order_key, [])
        if message_id in order:
            order.remove(message_id)
        order.append(message_id)
        while len(order) > _CAP:
            dropped = order.pop(0)
            self._items.pop((account_id, chat_id, dropped), None)

    def contains(self, account_id: int, chat_id: int, message_id: int) -> bool:
        """Это сообщение уже пришло ответом opcode 64.

        Args:
            account_id: max_account.id.
            chat_id: Чат MAX.
            message_id: id сообщения.

        Returns:
            True, если запись ещё в журнале.
        """
        return (account_id, chat_id, message_id) in self._items

    def forget(self, account_id: int, chat_id: int, message_ids: set[int]) -> None:
        """Убирает то, что история MAX уже вернула.

        Args:
            account_id: max_account.id.
            chat_id: Чат MAX.
            message_ids: id, которые пришли со страницы истории.
        """
        order = self._order.get((account_id, chat_id))
        if order is None:
            return
        for message_id in message_ids:
            self._items.pop((account_id, chat_id, message_id), None)
            if message_id in order:
                order.remove(message_id)
        if not order:
            self._order.pop((account_id, chat_id), None)

    def pending(
        self,
        account_id: int,
        chat_id: int,
        before: int | None,
        history: list,
        *,
        page_size: int,
    ) -> list:
        """Свои отправки, которых нет на этой странице истории.

        На хвосте (before is None) добавляются сообщения не старше самого
        старого на неполной странице. На полной странице более старые
        остаются для листания вверх. На странице «старше before» сообщение
        новее курсора не подмешивается: оно принадлежит более новой странице.

        Args:
            account_id: max_account.id.
            chat_id: Чат MAX.
            before: Курсор страницы в миллисекундах или None для хвоста.
            history: То, что вернул fetch_history.
            page_size: Размер страницы Mini App.

        Returns:
            Сообщения, которые надо добавить к странице.
        """
        order = self._order.get((account_id, chat_id))
        if not order:
            return []
        seen = _ids(history)
        oldest = _oldest_time(history)
        full = len(history) >= page_size
        extra: list = []
        for message_id in order:
            if message_id in seen:
                continue
            message = self._items.get((account_id, chat_id, message_id))
            if message is None:
                continue
            moment = _message_time(message)
            if before is not None and (moment <= 0 or moment >= before):
                continue
            if before is None and full and oldest is not None and moment > 0 and moment < oldest:
                continue
            extra.append(message)
        return extra


def touch_last_message(client: object, message: object) -> None:
    """Ставит сообщение последним в чате, если оно не старше текущего.

    Список Mini App читает last_message. Без opcode 128 поле само не двигается,
    и превью расходится с лентой.

    Args:
        client: Клиент с уже загруженными чатами.
        message: Сообщение, которое только что ушло или пришло.
    """
    chat_id = as_int(getattr(message, "chat_id", None))
    if chat_id is None:
        return
    chat = _chat(client, chat_id)
    if chat is None:
        return
    current = getattr(chat, "last_message", None)
    if _keeps_current(current, message):
        return
    try:
        chat.last_message = message
    except Exception:
        return


def as_int(value: object) -> int | None:
    """Целое из int или десятичной строки.

    Args:
        value: Поле id или времени.

    Returns:
        int или None. bool не считается числом.
    """
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.lstrip("-").isdigit():
            return int(stripped)
    return None


def _chat(client: object, chat_id: int) -> object | None:
    """Чат из памяти клиента. Сравнивает id как числа.

    Args:
        client: Клиент.
        chat_id: id чата.

    Returns:
        Чат или None.
    """
    for chat in getattr(client, "chats", None) or []:
        if as_int(getattr(chat, "id", None)) == chat_id:
            return chat
    return None


def _keeps_current(current: object, incoming: object) -> bool:
    """Текущее последнее сообщение новее входящего.

    Args:
        current: Уже записанный last_message или None.
        incoming: Кандидат.

    Returns:
        True, если заменять не нужно.
    """
    if current is None:
        return False
    current_time = _message_time(current)
    incoming_time = _message_time(incoming)
    if incoming_time <= 0 < current_time:
        return True
    if incoming_time != current_time:
        return current_time > incoming_time
    current_id = as_int(getattr(current, "id", None)) or 0
    incoming_id = as_int(getattr(incoming, "id", None)) or 0
    return current_id > incoming_id


def _ids(history: list) -> set[int]:
    """id сообщений страницы.

    Args:
        history: Сообщения MAX.

    Returns:
        Множество целых id.
    """
    found: set[int] = set()
    for message in history:
        number = as_int(getattr(message, "id", None))
        if number is not None:
            found.add(number)
    return found


def _oldest_time(history: list) -> int | None:
    """Самое раннее положительное время на странице.

    Args:
        history: Сообщения MAX.

    Returns:
        Миллисекунды или None, если времени нет.
    """
    oldest: int | None = None
    for message in history:
        moment = _message_time(message)
        if moment <= 0:
            continue
        if oldest is None or moment < oldest:
            oldest = moment
    return oldest
