from types import SimpleNamespace

from pymax.exceptions import PyMaxError

import app.delivery.bridge as bridge_module
from app.bot.links import forum_topic_link, private_command_reply
from app.bot.setup import user_commands
from app.constants import HISTORY_IMPORT_LIMIT
from app.delivery.bridge import Bridge, _compose_body
from app.max_runtime.login_flow import auth_request_details, login_failure_kind
from app.max_runtime.providers import LoginInputTimeout


class _Notice:
    def __init__(self) -> None:
        self.events: list[str] = []

    async def started(self) -> None:
        self.events.append("started")

    async def finished(self) -> None:
        self.events.append("finished")


class _Row:
    def __init__(self, cursor: int | None, topic: int | None) -> None:
        self.id = 9
        self.last_sync_message_id = cursor
        self.telegram_topic_id = topic
        self.notifications_muted = False


class _Repo:
    def __init__(self, row: _Row, linked: bool) -> None:
        self.row = row
        self.linked = linked
        self.created: list[int] = []
        self.seen: list[int] = []

    async def get_or_create_chat(self, account_id: int, chat_id: int, title, chat_type) -> _Row:
        del account_id, title, chat_type
        self.created.append(chat_id)
        return self.row

    async def get_max_account(self, account_id: int):
        del account_id
        return SimpleNamespace(user_id=3)

    async def get_user_by_id(self, user_id: int):
        del user_id
        return SimpleNamespace(id=3, forum_chat_id=-100555, telegram_id=5)

    async def mark_seen(self, chat_row_id: int, message_id: int) -> None:
        del chat_row_id
        self.seen.append(message_id)
        self.row.last_sync_message_id = message_id

    async def has_message_link_in_telegram(
        self,
        chat_row_id: int,
        max_message_id: int,
        telegram_chat_id: int,
    ) -> bool:
        del chat_row_id, max_message_id, telegram_chat_id
        return self.linked

    async def max_linked_message_id(self, chat_row_id: int, telegram_chat_id: int) -> int | None:
        del chat_row_id, telegram_chat_id
        if not self.linked:
            return None
        return 10**18


def _message(message_id: int, moment: int, sender: int):
    return SimpleNamespace(
        id=message_id,
        time=moment,
        sender=sender,
        text="текст",
        attaches=[],
        chat_id=100,
        link=None,
    )


def _chat(chat_id: int, last_id: int | None, messages_count: int):
    return SimpleNamespace(
        id=chat_id,
        title="Аня" if last_id is not None else None,
        type=SimpleNamespace(value="DIALOG"),
        participants={7: 1, 8: 1} if last_id is not None else {7: 1},
        options=None,
        last_message=None if last_id is None else SimpleNamespace(id=last_id),
        messages_count=messages_count,
    )


class _Client:
    def __init__(self, chats: list, history: list) -> None:
        self.me = SimpleNamespace(contact=SimpleNamespace(id=7, names=[]))
        self.contacts: list = []
        self.chats = chats
        self._history = history
        self.calls: list[tuple] = []

    async def fetch_history(self, chat_id: int, backward: int, from_time: int | None = None):
        self.calls.append((chat_id, backward, from_time))
        return self._history


async def test_first_sync_imports_last_messages_including_own_and_skips_empty(monkeypatch) -> None:
    monkeypatch.setattr(bridge_module, "HISTORY_IMPORT_SEND_DELAY_SECONDS", 0)
    row = _Row(cursor=None, topic=None)
    repo = _Repo(row, linked=False)
    history = [_message(3, 3, 8), _message(1, 1, 7), _message(2, 2, 8)]
    client = _Client([_chat(101, None, 0), _chat(100, 3, 3)], history)
    client.contacts = [SimpleNamespace(id=8, names=[SimpleNamespace(name="Контакт без чата")])]
    bridge = Bridge(repo, None, None, None)
    forwarded: list[tuple] = []

    async def forward(
        account_id,
        client,
        message,
        *,
        advance_cursor=True,
        history_import=False,
        force_silent=False,
    ):
        del account_id, client, advance_cursor
        forwarded.append((message.id, history_import, force_silent, message.sender))
        row.telegram_topic_id = 42
        return True

    bridge.forward_max_message = forward
    notice = _Notice()
    await bridge.catch_up(1, client, notice)

    assert repo.created
    assert set(repo.created) == {100}
    assert [item[0] for item in forwarded] == [1, 2, 3]
    assert all(item[1] is True and item[2] is True for item in forwarded)
    assert forwarded[0][3] == 7
    assert repo.seen[-1] == 3
    assert notice.events == ["started", "finished"]
    assert client.calls[0][1] == HISTORY_IMPORT_LIMIT


async def test_downtime_catch_up_still_drops_own_messages(monkeypatch) -> None:
    monkeypatch.setattr(bridge_module, "CATCH_UP_SEND_DELAY_SECONDS", 0)
    row = _Row(cursor=1, topic=42)
    repo = _Repo(row, linked=True)
    history = [_message(1, 1, 8), _message(2, 2, 7), _message(3, 3, 8)]
    client = _Client([_chat(100, 3, 3)], history)
    bridge = Bridge(repo, None, None, None)
    forwarded: list[tuple] = []

    async def forward(
        account_id,
        client,
        message,
        *,
        advance_cursor=True,
        history_import=False,
        force_silent=False,
    ):
        del account_id, client, advance_cursor
        forwarded.append((message.id, history_import, force_silent))
        return True

    bridge.forward_max_message = forward
    notice = _Notice()
    await bridge.catch_up(1, client, notice)

    assert forwarded == [(3, False, False)]
    assert notice.events == []
    assert client.calls[0][1] == bridge_module.HISTORY_PAGE_SIZE


async def test_missing_topic_gets_history_without_moving_the_cursor(monkeypatch) -> None:
    monkeypatch.setattr(bridge_module, "HISTORY_IMPORT_SEND_DELAY_SECONDS", 0)
    row = _Row(cursor=3, topic=None)
    repo = _Repo(row, linked=False)
    history = [_message(1, 1, 7), _message(2, 2, 8), _message(3, 3, 8)]
    client = _Client([_chat(100, 3, 3)], history)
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
        del account_id, client, advance_cursor, force_silent
        assert history_import is True
        forwarded.append(message.id)
        row.telegram_topic_id = 42
        return True

    bridge.forward_max_message = forward
    notice = _Notice()
    await bridge.catch_up(1, client, notice)

    assert forwarded == [1, 2, 3]
    assert repo.seen == []
    assert row.last_sync_message_id == 3
    assert notice.events == ["started", "finished"]


async def test_live_own_message_is_copied_unless_it_is_an_echo() -> None:
    row = _Row(cursor=None, topic=42)
    repo = _Repo(row, linked=False)

    async def has_message_link(chat_row_id: int, message_id: int) -> bool:
        del chat_row_id, message_id
        return False

    async def add_message_links(*args, **kwargs) -> None:
        del args, kwargs

    repo.has_message_link = has_message_link
    repo.add_message_links = add_message_links
    bridge = Bridge(repo, SimpleNamespace(), None, None)
    copied: list[str] = []

    async def deliver(user, chat_row, title, message, body, reply_to, silent, quote=None):
        del user, chat_row, title, reply_to, silent, quote
        copied.append(body)
        return (-100555, [11])

    bridge._deliver = deliver
    client = SimpleNamespace(
        me=SimpleNamespace(contact=SimpleNamespace(id=7, names=[])),
        contacts=[],
        chats=[],
    )
    message = SimpleNamespace(
        id=9,
        chat_id=100,
        sender=7,
        text="из приложения",
        attaches=[],
        link=None,
    )
    assert await bridge.forward_max_message(1, client, message) is True
    assert copied == ["Вы:\nиз приложения"]

    bridge.remember_outgoing(100, 10)
    echo = SimpleNamespace(
        id=10,
        chat_id=100,
        sender=7,
        text="из темы",
        attaches=[],
        link=None,
    )
    assert await bridge.forward_max_message(1, client, echo) is True
    assert copied == ["Вы:\nиз приложения"]


def test_own_history_line_is_marked() -> None:
    message = SimpleNamespace(text="привет", sender=7, attaches=[])
    text = _compose_body(message, SimpleNamespace(contacts=[]), "DIALOG", as_own=True)
    assert text == "Вы:\nпривет"


def test_auth_request_log_keeps_lengths_and_drops_the_token() -> None:
    class Response:
        def model_dump(self) -> dict:
            return {
                "token": "secret-token",
                "code_length": 6,
                "request_count_left": 2,
                "request_max_duration": 60,
                "alt_action_duration": 0,
                "extra": 1,
            }

    text = " ".join(auth_request_details(Response()))
    assert "secret-token" not in text
    assert "code_length=6" in text
    assert "request_count_left=2" in text
    assert "request_max_duration=60" in text
    assert "alt_action_duration=0" in text
    assert "extra=1" in text


def test_login_failures_are_timeout_no2fa_or_other() -> None:
    assert login_failure_kind(LoginInputTimeout()) == "timeout"
    wrapped = RuntimeError("boom")
    wrapped.__cause__ = LoginInputTimeout()
    assert login_failure_kind(wrapped) == "timeout"

    class NoTwoFactor(Exception):
        def __init__(self) -> None:
            super().__init__("Логин ограничен. Требуется установить 2FA")
            self.error = "error.profile.active.session.no2fa"

    assert login_failure_kind(NoTwoFactor()) == "no2fa"
    assert login_failure_kind(RuntimeError("network")) == "other"


class _PhoneClient:
    def __init__(self, dialog, chat_id: int = 100) -> None:
        self.me = SimpleNamespace(contact=SimpleNamespace(id=7, names=[]))
        self.contacts: list = []
        self.chats: list = []
        self._dialog = dialog
        self._chat_id = chat_id
        self.lookups: list[int] = []

    async def search_by_phone(self, phone: str):
        del phone
        return SimpleNamespace(id=8, names=[SimpleNamespace(name="Аня")])

    async def add_contact(self, contact_id: int):
        return SimpleNamespace(
            id=contact_id,
            names=[SimpleNamespace(name="Аня")],
        )

    def get_chat_id(self, first: int, second: int) -> int:
        del first, second
        return self._chat_id

    async def get_chat(self, chat_id: int):
        self.lookups.append(chat_id)
        if self._dialog is None:
            raise PyMaxError("Chat not found")
        return self._dialog


async def test_new_dialog_imports_history_only_when_the_topic_is_new() -> None:
    row = _Row(cursor=None, topic=None)
    repo = _Repo(row, linked=False)
    bridge = Bridge(repo, None, None, None)
    imported: list[bool] = []

    async def ensure_topic(forum_chat_id: int, chat_row: _Row, title: str) -> int:
        del forum_chat_id, title
        chat_row.telegram_topic_id = 42
        return 42

    async def import_recent(*args, track_cursor: bool) -> None:
        del args
        imported.append(track_cursor)

    bridge._ensure_topic = ensure_topic
    bridge._import_recent = import_recent
    client = _PhoneClient(_chat(100, 3, 3))
    opened = await bridge.open_dialog(client, 1, -100555, "+79991234567")

    assert opened.ok is True
    assert opened.imported is True
    assert opened.topic_id == 42
    assert imported == [True]
    assert client.lookups == [100]


async def test_new_dialog_without_a_chat_does_not_ask_for_every_chat() -> None:
    row = _Row(cursor=None, topic=None)
    repo = _Repo(row, linked=False)
    bridge = Bridge(repo, None, None, None)

    async def ensure_topic(forum_chat_id: int, chat_row: _Row, title: str) -> int:
        del forum_chat_id, title
        chat_row.telegram_topic_id = 42
        return 42

    async def import_recent(*args, track_cursor: bool) -> None:
        del args, track_cursor
        raise AssertionError("пустой диалог не импортируется")

    bridge._ensure_topic = ensure_topic
    bridge._import_recent = import_recent
    client = _PhoneClient(None, chat_id=0)
    opened = await bridge.open_dialog(client, 1, -100555, "+79991234567")

    assert opened.ok is True
    assert opened.imported is False
    assert client.lookups == []


def test_private_commands_point_at_the_bot_and_new_is_in_the_menu() -> None:
    assert private_command_reply("max_bridge_bot") == (
        "Эта команда работает в личном чате с ботом: https://t.me/max_bridge_bot"
    )
    assert "https://t.me" not in private_command_reply(None)
    assert forum_topic_link(-1001234567890, 42) == "https://t.me/c/1234567890/42"
    assert "new" in {item.command for item in user_commands()}
