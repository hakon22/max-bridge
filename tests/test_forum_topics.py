from types import SimpleNamespace

from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError

from app.bot.handlers import forget_secret_message
from app.constants import GENERAL_TOPIC_ID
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
