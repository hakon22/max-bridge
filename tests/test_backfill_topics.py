from types import SimpleNamespace

from app.constants import HISTORY_IMPORT_LIMIT
from app.delivery.bridge import Bridge, _bind_history_chat
from app.titles import SAVED_MESSAGES_TITLE


def test_history_keeps_saved_chat_id_zero() -> None:
    saved = SimpleNamespace(id=1, chat_id=0)
    missing = SimpleNamespace(id=2, chat_id=None)
    _bind_history_chat([saved, missing], 0)
    assert saved.chat_id == 0
    assert missing.chat_id == 0


class _Bot:
    def __init__(self) -> None:
        self.created: list[tuple[int, str]] = []
        self.sent: list[dict] = []
        self._next_topic = 41

    async def create_forum_topic(self, chat_id: int, name: str):
        self.created.append((chat_id, name))
        topic_id = self._next_topic
        self._next_topic += 1
        return SimpleNamespace(message_thread_id=topic_id)

    async def edit_forum_topic(self, chat_id: int, topic_id: int, name: str | None = None):
        del chat_id, topic_id, name

    async def send_message(self, **kwargs):
        self.sent.append(kwargs)
        return SimpleNamespace(message_id=len(self.sent))


class _Repo:
    def __init__(self) -> None:
        self.rows: dict[int, SimpleNamespace] = {}

    async def get_or_create_chat(self, account_id, chat_id, title, chat_type):
        del account_id, chat_type
        row = self.rows.get(chat_id)
        if row is None:
            row = SimpleNamespace(
                id=10 if chat_id == 0 else 11,
                telegram_topic_id=None,
                title=title,
                last_sync_message_id=5,
                notifications_muted=False,
                max_chat_id=chat_id,
            )
            self.rows[chat_id] = row
        elif title:
            row.title = title
        return row

    async def set_topic(self, chat_row_id: int, topic_id: int) -> None:
        for row in self.rows.values():
            if row.id == chat_row_id:
                row.telegram_topic_id = topic_id

    async def get_max_account(self, account_id):
        del account_id
        return SimpleNamespace(user_id=3)

    async def get_user_by_id(self, user_id):
        del user_id
        return SimpleNamespace(id=3, forum_chat_id=-100555, telegram_id=5)

    async def has_message_link_in_telegram(self, chat_row_id, max_message_id, telegram_chat_id):
        del chat_row_id, max_message_id, telegram_chat_id
        return False

    async def add_message_links(self, *args, **kwargs) -> None:
        del args, kwargs

    async def mark_seen(self, chat_row_id, message_id) -> None:
        del chat_row_id, message_id


def _message(message_id: int, text: str):
    return SimpleNamespace(
        id=message_id,
        time=message_id,
        sender=999,
        text=text,
        attaches=[],
        chat_id=None,
        link=None,
    )


def _dialog(chat_id: int, peer: int | None, last_id: int, messages_count: int):
    participants = {618997018: 1}
    if peer is not None:
        participants[peer] = 1
    return SimpleNamespace(
        id=chat_id,
        title=None,
        type=SimpleNamespace(value="DIALOG"),
        participants=participants,
        options=None,
        last_message=SimpleNamespace(id=last_id),
        messages_count=messages_count,
        new_messages=0,
    )


async def test_backfill_creates_forum_topics_for_peer_and_saved_chat(monkeypatch) -> None:
    import app.delivery.bridge as bridge_module

    monkeypatch.setattr(bridge_module, "HISTORY_IMPORT_SEND_DELAY_SECONDS", 0)
    ag = _dialog(672452018, 999, 5, 1)
    saved = _dialog(0, None, 3, 3)
    history = {
        672452018: [_message(5, "Заставили?😂")],
        0: [_message(1, "раз"), _message(2, "два"), _message(3, "три")],
    }
    asked: list[tuple[int, int]] = []

    class Client:
        def __init__(self) -> None:
            self.chats = [ag, saved]
            self.contacts: list = []
            self.me = SimpleNamespace(contact=SimpleNamespace(id=618997018, names=[]))

        async def get_users(self, ids: list[int]):
            assert 0 not in ids
            return [SimpleNamespace(id=999, names=[SimpleNamespace(name="AG")], options=[])]

        async def fetch_history(self, chat_id: int, backward: int = 40, from_time=None):
            del from_time
            asked.append((chat_id, backward))
            return history[chat_id]

    bot = _Bot()
    bridge = Bridge(_Repo(), bot, None, None)
    await bridge.catch_up(1, Client(), None)

    assert asked == [(672452018, HISTORY_IMPORT_LIMIT), (0, HISTORY_IMPORT_LIMIT)]
    assert bot.created == [(-100555, "AG"), (-100555, SAVED_MESSAGES_TITLE)]
    assert [item["chat_id"] for item in bot.sent] == [-100555, -100555, -100555, -100555]
    assert [item["message_thread_id"] for item in bot.sent] == [41, 42, 42, 42]
    assert history[672452018][0].chat_id == 672452018
    assert all(item.chat_id == 0 for item in history[0])
    assert bridge._last_target == "forum:-100555:thread=42"


class _LinkedRepo(_Repo):
    def __init__(self) -> None:
        super().__init__()
        self.links: set[tuple[int, int, int]] = set()

    async def has_message_link(self, chat_row_id, max_message_id):
        return any(
            row_id == chat_row_id and message_id == max_message_id
            for row_id, message_id, _telegram_chat_id in self.links
        )

    async def has_message_link_in_telegram(self, chat_row_id, max_message_id, telegram_chat_id):
        return (chat_row_id, max_message_id, telegram_chat_id) in self.links

    async def mark_seen(self, chat_row_id, message_id) -> None:
        for row in self.rows.values():
            if row.id == chat_row_id:
                row.last_sync_message_id = message_id

    async def max_linked_message_id(self, chat_row_id, telegram_chat_id):
        found = [
            message_id
            for row_id, message_id, chat_id in self.links
            if row_id == chat_row_id and chat_id == telegram_chat_id
        ]
        return max(found) if found else None

    async def get_or_create_chat(self, account_id, chat_id, title, chat_type):
        row = await super().get_or_create_chat(account_id, chat_id, title, chat_type)
        row.last_sync_message_id = 11
        return row

    async def add_message_links(
        self,
        chat_row_id,
        max_message_id,
        telegram_chat_id,
        telegram_message_ids,
        direction,
    ) -> None:
        del direction
        if not telegram_message_ids:
            return
        self.links.add((chat_row_id, max_message_id, telegram_chat_id))


async def test_restart_does_not_import_a_topic_that_already_has_messages(monkeypatch) -> None:
    import app.delivery.bridge as bridge_module

    monkeypatch.setattr(bridge_module, "HISTORY_IMPORT_SEND_DELAY_SECONDS", 0)
    ag = _dialog(672229340, 999, 11, 11)
    history = {672229340: [_message(index, f"строка {index}") for index in range(1, 12)]}
    asked: list[int] = []

    class Client:
        def __init__(self) -> None:
            self.chats = [ag]
            self.contacts: list = []
            self.me = SimpleNamespace(contact=SimpleNamespace(id=618997018, names=[]))

        async def get_users(self, ids: list[int]):
            del ids
            return [SimpleNamespace(id=999, names=[SimpleNamespace(name="AG")], options=[])]

        async def fetch_history(self, chat_id: int, backward: int = 40, from_time=None):
            del backward, from_time
            asked.append(chat_id)
            return history[chat_id]

    bot = _Bot()
    repo = _LinkedRepo()
    bridge = Bridge(repo, bot, None, None)
    client = Client()
    await bridge.catch_up(1, client, None)
    sent = len(bot.sent)
    await bridge.catch_up(1, client, None)

    assert sent == 11
    assert len(bot.sent) == sent
    assert asked == [672229340]

    history[672229340].append(_message(12, "новое"))
    ag.last_message = SimpleNamespace(id=12)
    await bridge.catch_up(1, client, None)
    assert len(bot.sent) == 12
