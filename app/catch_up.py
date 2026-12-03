"""Какие сообщения MAX надо дослать после простоя.

Историю целиком не тащим: при первой привязке запоминаем текущий хвост
и молчим. Дальше досылаем только то, что новее сохранённого id.
"""

from dataclasses import dataclass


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
    limit: int,
) -> tuple[list[SyncItem], bool]:
    """Оставляет чужие сообщения новее курсора.

    Args:
        messages: Кусок истории, как его вернул MAX.
        last_sync_message_id: Последний id, который мы уже видели.
        own_sender_id: Наш id в MAX. Свои сообщения в Telegram не дублируем.
        limit: Сколько штук готов дослать за один заход.

    Returns:
        Пара: что дослать (по времени) и признак, что более старые не влезли в limit.
    """
    fresh = [
        item
        for item in messages
        if item.message_id > last_sync_message_id and item.sender_id != own_sender_id
    ]
    fresh.sort(key=lambda item: (item.time, item.message_id))
    if len(fresh) <= limit:
        return fresh, False
    return fresh[-limit:], True
