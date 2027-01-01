from types import SimpleNamespace

from pymax.types.domain import Chat

import app.delivery.bridge as bridge_module
import app.webapp.pymax_compat  # noqa: F401
from app.catch_up import chat_has_messages
from app.delivery.bridge import Bridge
from app.max_chats import chat_for_incoming, load_account_chats


class _ListClient:
    def __init__(self) -> None:
        self.chats = [
            SimpleNamespace(
                id=0,
                title="Безопасность",
                last_message=SimpleNamespace(id=1),
                messages_count=1,
                last_event_time=1,
            )
        ]
        self.markers: list[int] = []
        self.folder_requests: list[list[int]] = []
        self.invoke_calls = 0

    async def invoke(self, opcode: int, payload: dict):
        del opcode, payload
        self.invoke_calls += 1
        raise AssertionError("список чатов больше не ходит сырым invoke")

    async def fetch_chats(self, marker: int):
        self.markers.append(marker)
        if len(self.markers) == 1:
            return [
                SimpleNamespace(
                    id=chat_id,
                    title=f"чат {chat_id}",
                    type="DIALOG",
                    last_event_time=5_000_000 - chat_id,
                    last_message=SimpleNamespace(id=chat_id),
                    messages_count=1,
                    participants={7: 1, 8: 1},
                    options=None,
                )
                for chat_id in range(1, 4)
            ]
        if len(self.markers) == 2:
            return [
                SimpleNamespace(
                    id=500,
                    title="чат 500",
                    type="DIALOG",
                    last_event_time=1_400_000,
                    last_message=SimpleNamespace(id=500),
                    messages_count=1,
                    participants={7: 1, 8: 1},
                    options=None,
                )
            ]
        return []

    async def get_folders(self, folder_sync: int):
        del folder_sync
        return SimpleNamespace(
            folders=[
                SimpleNamespace(title="Все", include=[]),
                SimpleNamespace(title="Новые", include=[], filters=[0]),
                SimpleNamespace(title="Свои", include=[777, 0, 1]),
            ]
        )

    async def get_chats(self, chat_ids: list[int]):
        self.folder_requests.append(list(chat_ids))
        return [
            SimpleNamespace(
                id=chat_id,
                title="AG",
                type=SimpleNamespace(value="DIALOG"),
                last_message=SimpleNamespace(id=9),
                messages_count=1,
                participants={7: 1, 8: 1},
                options=None,
            )
            for chat_id in chat_ids
        ]


async def test_chat_list_pages_past_login_and_reads_folder_includes() -> None:
    client = _ListClient()
    chats = await load_account_chats(client)
    ids = {chat.id for chat in chats}

    assert 0 in ids
    assert 500 in ids
    assert 777 in ids
    assert 1 in ids
    assert client.folder_requests == [[777]]
    assert client.invoke_calls == 0
    assert client.markers[1] == 4_999_997
    assert len(client.markers) == 3


class _IncomingClient:
    def __init__(self) -> None:
        self.chats: list = []
        self.asked: list[int] = []

    async def get_chat(self, chat_id: int):
        self.asked.append(chat_id)
        return SimpleNamespace(id=chat_id, title="AG")


async def test_fetch_chats_keeps_paging_when_the_first_page_is_short() -> None:
    pages = [
        [
            SimpleNamespace(id=1, last_event_time=5_000, last_message=SimpleNamespace(id=1)),
            SimpleNamespace(id=2, last_event_time=4_000, last_message=SimpleNamespace(id=2)),
        ],
        [SimpleNamespace(id=500, last_event_time=1_400, last_message=SimpleNamespace(id=3))],
        [],
    ]
    seen: list[int] = []

    class Client:
        chats: list = []

        async def fetch_chats(self, marker: int):
            seen.append(marker)
            return pages.pop(0)

    chats = await load_account_chats(Client())
    assert {chat.id for chat in chats} == {1, 2, 500}
    assert seen[1] == 4_000
    assert len(seen) == 3


async def test_incoming_message_loads_a_chat_that_login_did_not_return() -> None:
    client = _IncomingClient()
    chat = await chat_for_incoming(client, 500)
    assert chat is not None
    assert chat.title == "AG"
    assert client.asked == [500]
    assert client.chats[0].id == 500

    again = await chat_for_incoming(client, 500)
    assert again is chat
    assert client.asked == [500]
    assert await chat_for_incoming(client, 0) is None
    assert client.asked == [500]


class _Row:
    def __init__(self) -> None:
        self.id = 9
        self.last_sync_message_id = None
        self.telegram_topic_id = None
        self.notifications_muted = False


class _Repo:
    def __init__(self, row: _Row) -> None:
        self.row = row
        self.created: list[int] = []

    async def get_or_create_chat(self, account_id, chat_id, title, chat_type):
        del account_id, title, chat_type
        self.created.append(chat_id)
        return self.row

    async def get_max_account(self, account_id):
        del account_id
        return SimpleNamespace(user_id=3)

    async def get_user_by_id(self, user_id):
        del user_id
        return SimpleNamespace(id=3, forum_chat_id=-100555, telegram_id=5)

    async def mark_seen(self, chat_row_id, message_id):
        del chat_row_id
        self.row.last_sync_message_id = message_id

    async def has_message_link_in_telegram(self, chat_row_id, max_message_id, telegram_chat_id):
        del chat_row_id, max_message_id, telegram_chat_id
        return False

    async def max_linked_message_id(self, chat_row_id, telegram_chat_id):
        del chat_row_id, telegram_chat_id
        return None


async def test_catch_up_imports_a_dialog_that_login_omitted(monkeypatch) -> None:
    monkeypatch.setattr(bridge_module, "HISTORY_IMPORT_SEND_DELAY_SECONDS", 0)
    client = _ListClient()
    client.chats = []
    client.me = SimpleNamespace(contact=SimpleNamespace(id=7, names=[]))
    client.contacts = []

    async def fetch_history(chat_id, backward, from_time=None):
        del backward, from_time
        return [
            SimpleNamespace(
                id=3,
                time=3,
                sender=8,
                text="есть",
                attaches=[],
                chat_id=chat_id,
                link=None,
            )
        ]

    client.fetch_history = fetch_history
    row = _Row()
    repo = _Repo(row)
    bridge = Bridge(repo, None, None, None)
    forwarded: list[int] = []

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
        forwarded.append(message.chat_id)
        row.telegram_topic_id = 42
        return True

    bridge.forward_max_message = forward
    await bridge.catch_up(1, client, None)

    assert 500 in repo.created
    assert 777 in repo.created
    assert 500 in forwarded


def _short_list_chat() -> dict:
    return {
        "id": 619000111,
        "type": "DIALOG",
        "status": "ACTIVE",
        "owner": 618997018,
        "participants": {"618997018": 1, "999": 1},
        "lastEventTime": 1_734_567_890_123,
        "newMessages": 1,
        "title": "AG",
        "lastMessage": {
            "text": "Заставили?😂",
            "time": 1_734_567_890_123,
            "sender": 999,
        },
    }


async def test_short_chats_list_last_message_is_kept_and_imported(monkeypatch) -> None:
    monkeypatch.setattr(bridge_module, "HISTORY_IMPORT_SEND_DELAY_SECONDS", 0)

    class Client:
        def __init__(self) -> None:
            self.chats: list = []
            self.me = SimpleNamespace(contact=SimpleNamespace(id=618997018, names=[]))
            self.contacts: list = []

        async def fetch_chats(self, marker: int):
            del marker
            return [Chat.model_validate(_short_list_chat())]

        async def fetch_history(self, chat_id, backward, from_time=None):
            del backward, from_time
            return [
                SimpleNamespace(
                    id=22,
                    time=22,
                    sender=999,
                    text="Заставили?😂",
                    attaches=[],
                    chat_id=chat_id,
                    link=None,
                )
            ]

    client = Client()
    chats = await load_account_chats(client)
    assert [chat.id for chat in chats] == [619000111]
    assert chat_has_messages(chats[0]) is True

    row = _Row()
    repo = _Repo(row)
    bridge = Bridge(repo, None, None, None)
    forwarded: list[int] = []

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
        forwarded.append(message.id)
        row.telegram_topic_id = 42
        return True

    bridge.forward_max_message = forward
    await bridge.catch_up(1, client, None)
    assert forwarded == [22]
    assert 619000111 in repo.created
