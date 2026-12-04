import app.delivery.bridge as bridge_module
from app.catch_up import (
    SyncItem,
    advanced_cursor,
    chat_has_messages,
    next_history_from_time,
    page_reached_cursor,
    select_missed_messages,
    select_recent_messages,
)
from app.constants import HISTORY_IMPORT_LIMIT, HISTORY_PAGE_SIZE
from app.delivery.bridge import Bridge
from app.text_chunks import split_text


def test_split_text_respects_the_limit() -> None:
    assert split_text("", 10) == []
    assert split_text("привет", 10) == ["привет"]
    assert split_text("abcdef", 2) == ["ab", "cd", "ef"]


def test_cursor_at_the_tail_means_nothing_to_forward() -> None:
    chosen = select_missed_messages(
        [SyncItem(1, 10, 7), SyncItem(2, 11, 8)],
        last_sync_message_id=2,
        own_sender_id=7,
    )
    assert chosen == []


def test_missed_messages_keep_every_foreign_one_in_time_order() -> None:
    messages = [
        SyncItem(4, 13, 8),
        SyncItem(1, 10, 99),
        SyncItem(3, 12, 5),
        SyncItem(2, 11, 5),
    ]
    chosen = select_missed_messages(
        messages,
        last_sync_message_id=0,
        own_sender_id=8,
    )
    assert [item.message_id for item in chosen] == [1, 2, 3]


def test_recent_history_keeps_own_messages_and_stops_at_the_limit() -> None:
    messages = [SyncItem(index, index, 7 if index % 2 == 0 else 8) for index in range(1, 60)]
    chosen = select_recent_messages(messages, limit=HISTORY_IMPORT_LIMIT)
    assert len(chosen) == HISTORY_IMPORT_LIMIT
    assert chosen[0].message_id == 40
    assert chosen[-1].message_id == 59
    assert any(item.sender_id == 7 for item in chosen)
    assert [item.message_id for item in chosen] == list(range(40, 60))


def test_chat_without_messages_is_not_a_topic() -> None:
    empty = type("Chat", (), {"last_message": None, "messages_count": 0})()
    silent = type("Chat", (), {"last_message": None, "messages_count": None})()
    with_last = type("Chat", (), {"last_message": object(), "messages_count": 0})()
    counted = type("Chat", (), {"last_message": None, "messages_count": 3})()
    unread = type("Chat", (), {"last_message": None, "messages_count": 0, "new_messages": 1})()
    assert chat_has_messages(empty) is False
    assert chat_has_messages(silent) is False
    assert chat_has_messages(with_last) is True
    assert chat_has_messages(counted) is True
    assert chat_has_messages(unread) is True


def test_cursor_does_not_jump_over_a_message_that_is_not_delivered_yet() -> None:
    pending = [1, 2, 3]
    assert advanced_cursor(0, pending, {1}) == 1
    assert advanced_cursor(0, pending, {3}) == 0
    assert advanced_cursor(0, pending, {1, 3}) == 1
    assert advanced_cursor(0, pending, {1, 2, 3}) == 3


def test_history_pages_until_the_cursor_and_not_by_a_count_cap() -> None:
    full_page = list(range(200, 200 + HISTORY_PAGE_SIZE))
    assert page_reached_cursor(full_page, last_sync=10) is False
    full_page_at_cursor = list(range(10, 10 + HISTORY_PAGE_SIZE))
    assert page_reached_cursor(full_page_at_cursor, last_sync=10) is True
    short_page = list(range(HISTORY_PAGE_SIZE - 1))
    assert page_reached_cursor(short_page, last_sync=0) is True
    assert next_history_from_time(1_700_000_000, None) == 1_700_000_000_000
    assert next_history_from_time(5_000, 5_000) == 4_999
    assert next_history_from_time(1, 1) is None


class _HistoryMessage:
    def __init__(self, message_id: int, time: int) -> None:
        self.id = message_id
        self.time = time


class _HistoryClient:
    def __init__(self, pages: list[list[_HistoryMessage]]) -> None:
        self._pages = pages
        self.calls = 0

    async def fetch_history(self, chat_id: int, backward: int, from_time: int | None = None):
        assert backward == HISTORY_PAGE_SIZE
        page = self._pages[self.calls]
        self.calls += 1
        return page


async def test_history_loader_keeps_paging_until_the_cursor() -> None:
    page_size = HISTORY_PAGE_SIZE
    pages = [
        [_HistoryMessage(message_id, 3_000_000 + message_id) for message_id in range(150, 100, -1)],
        [_HistoryMessage(message_id, 2_000_000 + message_id) for message_id in range(100, 50, -1)],
        [_HistoryMessage(message_id, 1_000_000 + message_id) for message_id in range(50, 0, -1)],
    ]
    assert len(pages[0]) == page_size
    client = _HistoryClient(pages)
    history = await Bridge(None, None, None, None)._load_history(client, chat_id=7, last_sync=40)
    loaded = {item.id for item in history}
    assert 150 in loaded
    assert 41 in loaded
    assert 40 in loaded
    assert client.calls == 3


class _CursorRepository:
    def __init__(self) -> None:
        self.seen: list[int] = []

    async def mark_seen(self, chat_row_id: int, message_id: int) -> None:
        self.seen.append(message_id)


async def test_catch_up_stops_on_the_message_telegram_did_not_accept(monkeypatch) -> None:
    monkeypatch.setattr(bridge_module, "CATCH_UP_SEND_DELAY_SECONDS", 0)
    repository = _CursorRepository()
    bridge = Bridge(repository, None, None, None)

    async def forward(
        account_id,
        client,
        message,
        *,
        advance_cursor=True,
        history_import=False,
        force_silent=False,
    ):
        del account_id, client, advance_cursor, history_import, force_silent
        return message.id != 2

    bridge.forward_max_message = forward
    history = [_HistoryMessage(1, 1), _HistoryMessage(2, 2), _HistoryMessage(3, 3)]
    chosen = [SyncItem(1, 1, 5), SyncItem(2, 2, 5), SyncItem(3, 3, 5)]
    await bridge._deliver_missed(1, None, 9, 0, history, chosen)
    assert repository.seen == [1]
