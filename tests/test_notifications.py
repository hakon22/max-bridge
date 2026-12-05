"""Без группы-форума в личку уходит короткое уведомление, не сообщение и не файл."""

import logging
from types import SimpleNamespace

import pytest
from pymax.types.domain import PhotoAttachment
from sqlalchemy import BigInteger

from app.bot.handlers import GroupHandlers, PrivateHandlers
from app.bot.links import chat_app_link
from app.delivery.bridge import Bridge
from app.models import MessageDirection, MessageLink

_SNOW = 117729962288508103


def test_message_link_column_is_bigint() -> None:
    column = MessageLink.__table__.c.max_message_id
    assert isinstance(column.type, BigInteger)


def test_chat_link_keeps_the_id_in_the_start_param() -> None:
    link = chat_app_link("bridge_bot", _SNOW)
    assert link == f"https://t.me/bridge_bot?startapp=chat_{_SNOW}&mode=fullscreen"


class _Row:
    def __init__(self) -> None:
        self.id = 9
        self.max_chat_id = 100
        self.telegram_topic_id = None
        self.last_sync_message_id = None
        self.notifications_muted = False
        self.title = "Аня"


class _Repo:
    def __init__(self, row: _Row | None = None) -> None:
        self.row = row or _Row()
        self.seen: list[int] = []
        self.pairs: list[tuple] = []
        self.user = SimpleNamespace(id=3, forum_chat_id=None, telegram_id=5)

    async def get_or_create_chat(self, account_id, chat_id, title, chat_type):
        del account_id, chat_id, title, chat_type
        return self.row

    async def get_max_account(self, account_id):
        del account_id
        return SimpleNamespace(user_id=3)

    async def get_user_by_id(self, user_id):
        del user_id
        return self.user

    async def has_message_link(self, chat_row_id, max_message_id):
        del chat_row_id
        return any(item[0] == max_message_id for item in self.pairs)

    async def has_message_link_in_telegram(self, chat_row_id, max_message_id, telegram_chat_id):
        del chat_row_id, max_message_id, telegram_chat_id
        return False

    async def add_message_links(
        self,
        chat_row_id,
        max_message_id,
        telegram_chat_id,
        telegram_message_ids,
        direction,
    ):
        del chat_row_id
        for telegram_message_id in telegram_message_ids:
            self.pairs.append(
                (int(max_message_id), int(telegram_chat_id), int(telegram_message_id), direction)
            )

    async def mark_seen(self, chat_row_id, message_id):
        del chat_row_id
        self.seen.append(message_id)
        self.row.last_sync_message_id = message_id

    async def list_links_for_max_message(self, chat_row_id, message_id):
        del chat_row_id, message_id
        return []


class _Bot:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.media: list[str] = []
        self._next = 10

    async def get_me(self):
        return SimpleNamespace(username="bridge_bot")

    async def send_message(self, *args, **kwargs):
        self._next += 1
        self.sent.append(kwargs or {"args": args})
        return SimpleNamespace(message_id=self._next)

    async def send_photo(self, **kwargs):
        self.media.append("photo")
        return await self.send_message(**kwargs)

    async def send_document(self, **kwargs):
        self.media.append("document")
        return await self.send_message(**kwargs)


def _client(chat_type: str = "DIALOG", mark: int = 1):
    contact = SimpleNamespace(
        id=8,
        names=[SimpleNamespace(name="Аня", first_name=None, last_name=None)],
        options=[],
    )
    chat = SimpleNamespace(
        id=100,
        title="Работа" if chat_type != "DIALOG" else "Аня",
        type=SimpleNamespace(value=chat_type),
        participants={7: mark, 8: mark},
        options=None,
        last_message=SimpleNamespace(id=1),
        messages_count=2,
    )
    return SimpleNamespace(
        me=SimpleNamespace(contact=SimpleNamespace(id=7, names=[])),
        contacts=[contact],
        chats=[chat],
    )


def _message(message_id: int, text: str, sender: int = 8, attaches=None, moment: int = 20):
    return SimpleNamespace(
        id=message_id,
        chat_id=100,
        sender=sender,
        text=text,
        time=moment,
        attaches=attaches or [],
        link=None,
    )


def _bridge(repo: _Repo | None = None, bot: _Bot | None = None):
    repo = repo or _Repo()
    bot = bot or _Bot()
    return Bridge(repo, bot, None, None), repo, bot


async def test_dialog_notification_is_a_short_line_with_an_open_button() -> None:
    bridge, repo, bot = _bridge()
    text = "а" * 120
    delivered = await bridge.forward_max_message(1, _client(), _message(40, text))
    assert delivered is True
    assert bot.media == []
    assert len(bot.sent) == 1
    body = bot.sent[0]["text"]
    assert body.startswith("Аня: ")
    assert "Работа" not in body
    assert len(body.split(": ", 1)[1]) == 100
    button = bot.sent[0]["reply_markup"].inline_keyboard[0][0]
    assert button.text == "Открыть"
    assert button.url == "https://t.me/bridge_bot?startapp=chat_100&mode=fullscreen"
    assert repo.pairs[-1][3] == MessageDirection.INCOMING
    assert bot.sent[0]["disable_notification"] is False


async def test_group_notification_names_the_chat_and_a_photo_is_not_downloaded() -> None:
    bridge, _repo, bot = _bridge()
    photo = PhotoAttachment.model_validate(
        {
            "_type": "PHOTO",
            "baseUrl": "https://cdn.example/p.jpg",
            "height": 10,
            "width": 10,
            "photoId": 5,
            "photoToken": "token",
        }
    )
    message = _message(41, "", attaches=[photo])
    delivered = await bridge.forward_max_message(1, _client("CHAT"), message)
    assert delivered is True
    assert bot.media == []
    assert bot.sent[0]["text"] == "Работа · Аня: [Фото]"


async def test_forum_still_gets_live_messages_the_cursor_already_passed(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Курсор и чужая отметка прочтения не глушат тему. Это только режим без группы."""
    caplog.set_level(logging.INFO, logger="max_bridge")
    repo = _Repo()
    repo.user.forum_chat_id = -1005828324462
    repo.row.telegram_topic_id = 28
    repo.row.last_sync_message_id = _SNOW
    bridge, _repo, bot = _bridge(repo)
    copied: list[str] = []

    async def deliver(user, row, title, message, body, reply_to, silent, quote=None):
        del user, row, title, message, reply_to, silent, quote
        copied.append(body)
        return (-1005828324462, [11])

    bridge._deliver = deliver
    client = _client(mark=_SNOW)
    incoming = _message(_SNOW - 5, "привет")
    own = _message(_SNOW - 4, "своё", sender=7)
    assert await bridge.forward_max_message(1, client, incoming) is True
    assert await bridge.forward_max_message(1, client, own) is True
    assert copied == ["привет", "Вы:\nсвоё"]
    assert bot.sent == []
    assert "decision=delivered" in caplog.text
    assert "reason=forum" in caplog.text
    assert "max_message=" + str(_SNOW - 5) in caplog.text


async def test_own_and_already_read_messages_stay_quiet() -> None:
    bridge, repo, bot = _bridge()
    client = _client(mark=50)
    assert await bridge.forward_max_message(1, client, _message(40, "своё", sender=7)) is True
    assert await bridge.forward_max_message(1, client, _message(41, "уже прочитал")) is True
    assert bot.sent == []
    assert repo.seen == [40, 41]


async def test_muted_chat_notifies_without_sound() -> None:
    repo = _Repo()
    repo.row.notifications_muted = True
    bridge, _repo, bot = _bridge(repo)
    assert await bridge.forward_max_message(1, _client(), _message(40, "тихо")) is True
    assert bot.sent[0]["disable_notification"] is True


class _HistoryRepo(_Repo):
    def __init__(self) -> None:
        super().__init__()
        self.created: list[int] = []

    async def get_or_create_chat(self, account_id, chat_id, title, chat_type):
        del account_id, title, chat_type
        self.created.append(chat_id)
        return self.row


class _HistoryClient:
    def __init__(self) -> None:
        self.me = SimpleNamespace(contact=SimpleNamespace(id=7, names=[]))
        self.contacts: list = []
        self.calls: list = []
        self.chats = [
            SimpleNamespace(
                id=100,
                title="Аня",
                type=SimpleNamespace(value="DIALOG"),
                participants={7: 1, 8: 1},
                options=None,
                last_message=SimpleNamespace(id=_SNOW),
                messages_count=3,
            )
        ]

    async def fetch_history(self, chat_id, backward, from_time=None):
        self.calls.append((chat_id, backward, from_time))
        return []


async def test_without_a_forum_history_is_not_imported() -> None:
    repo = _HistoryRepo()
    client = _HistoryClient()
    bridge = Bridge(repo, _Bot(), None, None)
    await bridge.catch_up(1, client, None)
    assert client.calls == []
    assert repo.seen == [_SNOW]
    assert repo.row.last_sync_message_id == _SNOW


class _Answers:
    def __init__(self, chat_id: int, user_id: int) -> None:
        self.chat = SimpleNamespace(id=chat_id, is_forum=True)
        self.from_user = SimpleNamespace(id=user_id)
        self.lines: list[str] = []

    async def answer(self, text: str, **kwargs) -> None:
        del kwargs
        self.lines.append(text)


class _Users:
    def __init__(self, forum_chat_id: int | None) -> None:
        self.user = SimpleNamespace(id=3, telegram_id=5, forum_chat_id=forum_chat_id)
        self.cleared = False

    async def get_user_by_telegram_id(self, telegram_id: int):
        del telegram_id
        return self.user

    async def find_user_by_forum(self, forum_chat_id: int):
        del forum_chat_id
        return self.user

    async def clear_forum(self, user_id: int) -> None:
        del user_id
        self.cleared = True
        self.user.forum_chat_id = None


async def test_unbind_and_private_hint_point_at_the_mini_app() -> None:
    users = _Users(-100)
    context = SimpleNamespace(repository=users)
    message = _Answers(-100, 5)
    await GroupHandlers(context).unbind_group(message)
    assert users.cleared is True
    assert message.lines == [
        "Группа отвязана. Буду присылать уведомления в личку, отвечайте в Mini App. "
        "/bind — вернуть темы."
    ]
    private = _Answers(5, 5)
    await PrivateHandlers(context).fallback(private)
    assert "Mini App" in private.lines[0]
    users.user.forum_chat_id = -100
    private.lines.clear()
    await PrivateHandlers(context).fallback(private)
    assert "темах группы" in private.lines[0]
