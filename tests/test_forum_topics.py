from types import SimpleNamespace

import pytest
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError

import app.delivery.bridge as bridge_module
from app.bot.handlers import forget_secret_message
from app.constants import GENERAL_TOPIC_ID, HISTORY_IMPORT_LIMIT
from app.delivery.bridge import Bridge, _chat_title, _remember_peers
from app.max_runtime.manager import MaxManager
from app.titles import MAX_SERVICE_TITLE


def _bad(message: str) -> TelegramBadRequest:
    return TelegramBadRequest(SimpleNamespace(), message)


class _Bot:
    def __init__(self, edit_error: Exception | None = None, delete_error: Exception | None = None):
        self.edits: list[tuple] = []
        self.created: list[str] = []
        self.deleted: list[int] = []
        self.edit_error = edit_error
        self.delete_error = delete_error

    async def edit_forum_topic(self, chat_id: int, topic_id: int, name: str | None = None):
        if self.edit_error is not None:
            raise self.edit_error
        self.edits.append((chat_id, topic_id, name))

    async def create_forum_topic(self, chat_id: int, name: str):
        del chat_id
        self.created.append(name)
        return SimpleNamespace(message_thread_id=88)

    async def delete_forum_topic(self, chat_id: int, message_thread_id: int):
        del chat_id
        if self.delete_error is not None:
            raise self.delete_error
        self.deleted.append(message_thread_id)


class _Row:
    def __init__(self, topic: int | None) -> None:
        self.id = 3
        self.telegram_topic_id = topic
        self.title = "Чат 619538753"


class _Repo:
    def __init__(self) -> None:
        self.topics: list[tuple[int, int]] = []

    async def set_topic(self, chat_row_id: int, topic_id: int) -> None:
        self.topics.append((chat_row_id, topic_id))


async def test_catch_up_renames_the_security_topic_without_a_second_one() -> None:
    peer = _user(543835, "Безопасность")
    chat = _dialog(543835)
    chat.last_message = SimpleNamespace(id=5)
    chat.messages_count = 1
    client = SimpleNamespace(
        me=SimpleNamespace(contact=SimpleNamespace(id=618997018)),
        contacts=[],
        chats=[chat],
    )

    async def get_users(ids: list[int]):
        assert ids == [543835]
        return [peer]

    client.get_users = get_users
    bot = _Bot()
    row = _Row(17)
    row.last_sync_message_id = 5

    class Repo(_Repo):
        async def get_or_create_chat(self, account_id, chat_id, title, chat_type):
            del account_id, chat_id, chat_type
            assert title == MAX_SERVICE_TITLE
            return row

        async def get_max_account(self, account_id):
            del account_id
            return SimpleNamespace(user_id=3)

        async def get_user_by_id(self, user_id):
            del user_id
            return SimpleNamespace(forum_chat_id=-100)

        async def has_message_link_in_telegram(self, chat_row_id, max_message_id, telegram_chat_id):
            del chat_row_id, max_message_id, telegram_chat_id
            return True

        async def max_linked_message_id(self, chat_row_id, telegram_chat_id):
            del chat_row_id, telegram_chat_id
            return 5

    bridge = Bridge(Repo(), bot, None, None)
    await bridge.catch_up(1, client, None)
    assert bot.edits == [(-100, 17, MAX_SERVICE_TITLE)]
    assert bot.created == []


async def test_existing_topic_is_renamed_and_not_created_again() -> None:
    bot = _Bot()
    repo = _Repo()
    bridge = Bridge(repo, bot, None, None)
    row = _Row(17)
    topic_id = await bridge._ensure_topic(-100, row, MAX_SERVICE_TITLE)
    assert topic_id == 17
    assert bot.created == []
    assert bot.edits == [(-100, 17, MAX_SERVICE_TITLE)]


async def test_missing_topic_is_created_once() -> None:
    bot = _Bot(edit_error=_bad("message thread not found"))
    repo = _Repo()
    bridge = Bridge(repo, bot, None, None)
    row = _Row(17)
    topic_id = await bridge._ensure_topic(-100, row, MAX_SERVICE_TITLE)
    assert topic_id == 88
    assert bot.created == [MAX_SERVICE_TITLE]
    assert repo.topics == [(3, 88)]


async def test_topic_not_modified_keeps_the_mapping() -> None:
    bot = _Bot(edit_error=_bad("TOPIC_NOT_MODIFIED"))
    bridge = Bridge(_Repo(), bot, None, None)
    row = _Row(17)
    topic_id = await bridge._ensure_topic(-100, row, MAX_SERVICE_TITLE)
    assert topic_id == 17
    assert bot.created == []
    assert row.telegram_topic_id == 17


async def test_unlink_deletes_topics_and_ignores_a_missing_one() -> None:
    bot = _Bot(delete_error=_bad("message thread not found"))
    bridge = Bridge(None, bot, None, None)
    chats = [
        SimpleNamespace(telegram_topic_id=GENERAL_TOPIC_ID),
        SimpleNamespace(telegram_topic_id=None),
        SimpleNamespace(telegram_topic_id=17),
    ]
    await bridge.remove_forum_topics(-100, chats)
    assert bot.deleted == []

    bot.delete_error = TelegramForbiddenError(SimpleNamespace(), "not enough rights")
    await bridge.remove_forum_topics(-100, chats)
    assert bot.deleted == []

    bot.delete_error = None
    await bridge.remove_forum_topics(-100, chats)
    assert bot.deleted == [17]


class _AccountRepo:
    def __init__(self) -> None:
        self.order: list[str] = []

    async def get_max_account_by_user_id(self, user_id: int):
        del user_id
        return SimpleNamespace(id=4)

    async def get_user_by_id(self, user_id: int):
        del user_id
        self.order.append("user")
        return SimpleNamespace(forum_chat_id=-100)

    async def list_account_chats(self, account_id: int):
        del account_id
        self.order.append("chats")
        return [SimpleNamespace(telegram_topic_id=17)]

    async def delete_max_account(self, account_id: int) -> None:
        del account_id
        self.order.append("delete")


async def test_unlink_drops_topics_before_the_account_row() -> None:
    repo = _AccountRepo()
    seen: list[int] = []

    class BridgeStub:
        async def remove_forum_topics(self, forum_chat_id: int, chats: list) -> None:
            del chats
            seen.append(forum_chat_id)
            repo.order.append("topics")

    manager = MaxManager(repo, None, BridgeStub(), None, None)
    assert await manager.unlink(9) is True
    assert seen == [-100]
    assert repo.order == ["user", "chats", "topics", "delete"]


def _dialog(peer_id: int):
    return SimpleNamespace(
        id=619538753,
        title=None,
        type=SimpleNamespace(value="DIALOG"),
        participants={618997018: 1, peer_id: 1},
        options=None,
    )


def _user(user_id: int, name: str):
    return SimpleNamespace(id=user_id, names=[SimpleNamespace(name=name)], options=[])


def test_security_peer_in_contacts_titles_the_chat_max() -> None:
    client = SimpleNamespace(
        me=SimpleNamespace(contact=SimpleNamespace(id=618997018)),
        contacts=[_user(543835, "Безопасность")],
        chats=[],
    )
    assert _chat_title(client, _dialog(543835)) == MAX_SERVICE_TITLE


async def test_missing_security_peer_is_loaded_before_the_title() -> None:
    loaded = _user(543835, "  безопасность ")
    client = SimpleNamespace(
        me=SimpleNamespace(contact=SimpleNamespace(id=618997018)),
        contacts=[],
        chats=[],
    )

    async def get_users(ids: list[int]):
        assert ids == [543835]
        return [loaded]

    client.get_users = get_users
    chat = _dialog(543835)
    await _remember_peers(client, chat)
    assert client.contacts == [loaded]
    assert _chat_title(client, chat) == MAX_SERVICE_TITLE


async def test_code_and_password_messages_are_deleted_without_their_text() -> None:
    deleted = {"value": False}

    class Message:
        text = "48291"

        async def delete(self) -> None:
            deleted["value"] = True

    await forget_secret_message(Message())
    assert deleted["value"] is True

    class Broken:
        async def delete(self) -> None:
            raise RuntimeError("secret-48291")

    await forget_secret_message(Broken())


def _voice_message(message_id: int, moment: int):
    return SimpleNamespace(
        id=message_id,
        time=moment,
        sender=8,
        text=f"строка {message_id}",
        attaches=[],
        chat_id=100,
        link=None,
    )


class _RecoverBot:
    def __init__(self, topic_error: str) -> None:
        self.topic_error = topic_error
        self.sent: list[dict] = []
        self.created: list[str] = []
        self.edits: list[tuple] = []
        self._next = 500

    async def edit_forum_topic(self, chat_id: int, topic_id: int, name: str | None = None):
        self.edits.append((chat_id, topic_id, name))

    async def create_forum_topic(self, chat_id: int, name: str):
        del chat_id
        self.created.append(name)
        return SimpleNamespace(message_thread_id=88)

    async def send_message(self, **kwargs):
        if kwargs.get("message_thread_id") == 17:
            raise _bad(self.topic_error)
        self._next += 1
        self.sent.append(kwargs)
        return SimpleNamespace(message_id=self._next)


class _RecoverRepo:
    def __init__(self) -> None:
        self.row = SimpleNamespace(
            id=9,
            max_chat_id=100,
            telegram_topic_id=17,
            last_sync_message_id=None,
            notifications_muted=False,
            title="Аня",
        )
        self.links: set[int] = set()
        self.cleared = 0
        self.topics: list[int] = []

    async def get_or_create_chat(self, account_id, chat_id, title, chat_type):
        del account_id, chat_id, title, chat_type
        return self.row

    async def get_max_account(self, account_id):
        del account_id
        return SimpleNamespace(user_id=3)

    async def get_user_by_id(self, user_id):
        del user_id
        return SimpleNamespace(id=3, forum_chat_id=-100, telegram_id=5)

    async def set_topic(self, chat_row_id: int, topic_id: int) -> None:
        del chat_row_id
        self.topics.append(topic_id)
        self.row.telegram_topic_id = topic_id

    async def clear_topic(self, chat_row_id: int) -> None:
        del chat_row_id
        self.row.telegram_topic_id = None

    async def clear_message_links(self, chat_row_id: int) -> None:
        del chat_row_id
        self.cleared += 1
        self.links.clear()

    async def has_message_link(self, chat_row_id: int, message_id: int) -> bool:
        del chat_row_id
        return message_id in self.links

    async def has_message_link_in_telegram(
        self,
        chat_row_id: int,
        max_message_id: int,
        telegram_chat_id: int,
    ) -> bool:
        del chat_row_id, telegram_chat_id
        return max_message_id in self.links

    async def add_message_links(
        self,
        chat_row_id: int,
        max_message_id: int,
        telegram_chat_id: int,
        telegram_message_ids: list[int],
        direction,
    ) -> None:
        del chat_row_id, telegram_chat_id, telegram_message_ids, direction
        self.links.add(max_message_id)

    async def mark_seen(self, chat_row_id: int, message_id: int) -> None:
        del chat_row_id
        self.row.last_sync_message_id = message_id


def _recover_client(history: list):
    chat = SimpleNamespace(
        id=100,
        title="Аня",
        type=SimpleNamespace(value="DIALOG"),
        participants={7: 1, 8: 1},
        options=None,
        last_message=SimpleNamespace(id=5),
        messages_count=2,
    )
    client = SimpleNamespace(
        me=SimpleNamespace(contact=SimpleNamespace(id=7, names=[])),
        contacts=[_user(8, "Аня")],
        chats=[chat],
    )

    async def fetch_history(chat_id: int, backward: int = 40, from_time=None):
        del chat_id, from_time
        client.asked = backward
        return history

    client.fetch_history = fetch_history
    client.asked = None
    return client


async def test_deleted_topic_is_rebuilt_and_refilled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bridge_module, "HISTORY_IMPORT_SEND_DELAY_SECONDS", 0)
    repo = _RecoverRepo()
    bot = _RecoverBot("TOPIC_DELETED")
    bridge = Bridge(repo, bot, None, None)
    bridge._topic_names[(-100, 17)] = "Аня"
    client = _recover_client([_voice_message(4, 4), _voice_message(5, 5)])
    delivered = await bridge.forward_max_message(1, client, _voice_message(5, 5))
    assert delivered is True
    assert bot.edits == []
    assert bot.created == ["Аня"]
    assert repo.cleared == 1
    assert repo.topics == [88]
    assert repo.row.telegram_topic_id == 88
    threads = [item.get("message_thread_id") for item in bot.sent]
    assert threads == [88, 88]
    assert all(item["chat_id"] == -100 for item in bot.sent)
    assert [item["text"] for item in bot.sent] == ["строка 4", "строка 5"] or [
        item["text"] for item in bot.sent
    ] == ["строка 5", "строка 4"]
    texts = [item["text"] for item in bot.sent]
    assert texts == ["строка 5", "строка 4"]
    assert texts.count("строка 5") == 1
    assert client.asked == HISTORY_IMPORT_LIMIT
    sent_after = len(bot.sent)
    await bridge._import_recent(1, client, client.chats[0], repo.row.id, 7, track_cursor=False)
    assert len(bot.sent) == sent_after


async def test_unrelated_button_error_still_falls_back_to_direct_messages() -> None:
    repo = _RecoverRepo()
    bot = _RecoverBot("message to be replied not found")
    bridge = Bridge(repo, bot, None, None)
    bridge._topic_names[(-100, 17)] = "Аня"
    client = _recover_client([_voice_message(5, 5)])
    delivered = await bridge.forward_max_message(1, client, _voice_message(5, 5))
    assert delivered is True
    assert bot.created == []
    assert repo.cleared == 0
    assert repo.row.telegram_topic_id == 17
    assert bot.sent[0]["chat_id"] == 5
    assert "message_thread_id" not in bot.sent[0]
    assert "Не смог написать в тему" in bot.sent[0]["text"]
