from app.catch_up import SyncItem, select_missed_messages
from app.text_chunks import split_text


def test_split_text_respects_the_limit() -> None:
    assert split_text("", 10) == []
    assert split_text("привет", 10) == ["привет"]
    assert split_text("abcdef", 2) == ["ab", "cd", "ef"]


def test_first_link_cursor_means_nothing_to_forward() -> None:
    # Курсор уже стоит на последнем сообщении — досылать нечего.
    chosen, truncated = select_missed_messages(
        [SyncItem(1, 10, 7), SyncItem(2, 11, 8)],
        last_sync_message_id=2,
        own_sender_id=7,
        limit=10,
    )
    assert chosen == []
    assert truncated is False


def test_own_messages_are_not_forwarded_and_limit_keeps_the_newest() -> None:
    messages = [
        SyncItem(1, 10, 99),
        SyncItem(2, 11, 5),
        SyncItem(3, 12, 5),
        SyncItem(4, 13, 8),
    ]
    chosen, truncated = select_missed_messages(
        messages,
        last_sync_message_id=0,
        own_sender_id=8,
        limit=2,
    )
    assert [item.message_id for item in chosen] == [2, 3]
    assert truncated is True
