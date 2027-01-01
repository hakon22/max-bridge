"""Ответы: пара id в обе стороны, цитата и reply_to PyMax."""

import asyncio
import logging
from types import SimpleNamespace

import pytest
from aiogram.exceptions import TelegramBadRequest
from pymax.api.messages.payloads import ReplyLink
from pymax.exceptions import ApiError
from pymax.types.domain.enums import LinkType

import app.delivery.bridge as bridge_module
from app.delivery.bridge import Bridge
from app.media_cache import MediaCache
from app.models import MessageDirection
from app.webapp.present import present_message
from app.webapp.service import MiniAppService, WebAppError


def _bad(message: str) -> TelegramBadRequest:
    return TelegramBadRequest(SimpleNamespace(), message)


class _Links:
    """Пары id в памяти. Так же их читает репозиторий: в обе стороны."""

    def __init__(self) -> None:
        self.row = SimpleNamespace(
            id=9,
            max_chat_id=100,
            telegram_topic_id=17,
            last_sync_message_id=None,
            notifications_muted=False,
            title="Аня",
        )
        self.pairs: list[tuple[int, int, int, MessageDirection]] = []

    async def get_or_create_chat(self, account_id, chat_id, title, chat_type):
        del account_id, chat_id, title, chat_type
        return self.row

    async def get_chat_by_topic(self, account_id, topic_id):
        del account_id
        if topic_id != self.row.telegram_topic_id:
            return None
        return self.row

    async def get_max_account(self, account_id):
        del account_id
        return SimpleNamespace(user_id=3)

    async def get_user_by_id(self, user_id):
        del user_id
        return SimpleNamespace(id=3, forum_chat_id=-100, telegram_id=5)

    async def set_topic(self, chat_row_id, topic_id):
        del chat_row_id
        self.row.telegram_topic_id = topic_id

    async def has_message_link(self, chat_row_id, max_message_id):
        del chat_row_id
        return any(item[0] == max_message_id for item in self.pairs)

    async def has_message_link_in_telegram(self, chat_row_id, max_message_id, telegram_chat_id):
        del chat_row_id
        return any(item[0] == max_message_id and item[1] == telegram_chat_id for item in self.pairs)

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
        self.row.last_sync_message_id = message_id

    async def find_telegram_message_id(self, chat_row_id, max_message_id, telegram_chat_id):
        del chat_row_id
        found = [
            item[2]
            for item in self.pairs
            if item[0] == max_message_id and item[1] == telegram_chat_id
        ]
        return min(found) if found else None

    async def list_links_for_max_message(self, chat_row_id, max_message_id):
        del chat_row_id
        found = []
        for max_id, chat_id, message_id, direction in self.pairs:
            if max_id != int(max_message_id):
                continue
            found.append(
                SimpleNamespace(
                    telegram_chat_id=chat_id,
                    telegram_message_id=message_id,
                    direction=direction,
                )
            )
        return found

    async def find_link_by_telegram(self, telegram_chat_id, telegram_message_id):
        for max_id, chat_id, message_id, direction in self.pairs:
            if chat_id == telegram_chat_id and message_id == telegram_message_id:
                return SimpleNamespace(max_message_id=max_id, direction=direction)
        return None


class _Bot:
    def __init__(self, reject_reply: bool = False) -> None:
        self.sent: list[dict] = []
        self.ids: list[int] = []
        self.reject_reply = reject_reply
        self._next = 500

    async def edit_forum_topic(self, chat_id, topic_id, name=None):
        del chat_id, topic_id, name

    async def create_forum_topic(self, chat_id, name):
        del chat_id, name
        return SimpleNamespace(message_thread_id=88)

    async def send_message(self, **kwargs):
        if self.reject_reply and kwargs.get("reply_parameters") is not None:
            self.reject_reply = False
            raise _bad("message to be replied not found")
        self._next += 1
        self.sent.append(kwargs)
        self.ids.append(self._next)
        return SimpleNamespace(message_id=self._next)

    async def send_photo(self, **kwargs):
        return await self.send_message(**kwargs)

    async def send_video(self, **kwargs):
        return await self.send_message(**kwargs)

    async def send_voice(self, **kwargs):
        return await self.send_message(**kwargs)

    async def send_audio(self, **kwargs):
        return await self.send_message(**kwargs)

    async def send_document(self, **kwargs):
        return await self.send_message(**kwargs)

    async def edit_message_text(self, text, chat_id=None, message_id=None, **kwargs):
        del kwargs
        self.sent.append({"edit": text, "chat_id": chat_id, "message_id": message_id})
        return SimpleNamespace(message_id=message_id)

    async def edit_message_caption(self, caption=None, chat_id=None, message_id=None, **kwargs):
        del kwargs
        self.sent.append({"caption": caption, "chat_id": chat_id, "message_id": message_id})
        return SimpleNamespace(message_id=message_id)

    async def delete_message(self, chat_id, message_id):
        self.sent.append({"delete": message_id, "chat_id": chat_id})
        return True


def _bridge(links: _Links | None = None, bot: _Bot | None = None) -> tuple[Bridge, _Links, _Bot]:
    links = links or _Links()
    bot = bot or _Bot()
    bridge = Bridge(links, bot, None, None)
    bridge._topic_names[(-100, 17)] = "Аня"
    return bridge, links, bot


def _client() -> SimpleNamespace:
    contact = SimpleNamespace(
        id=8,
        names=[SimpleNamespace(name="Аня", first_name=None, last_name=None)],
        options=[],
    )
    chat = SimpleNamespace(
        id=100,
        title="Аня",
        type=SimpleNamespace(value="DIALOG"),
        participants={7: 1, 8: 1},
        options=None,
        last_message=SimpleNamespace(id=1),
        messages_count=2,
    )
    return SimpleNamespace(
        me=SimpleNamespace(contact=SimpleNamespace(id=7, names=[])),
        contacts=[contact],
        chats=[chat],
    )


def _message(message_id: int, text: str, sender: int = 8, link=None, moment: int | None = None):
    return SimpleNamespace(
        id=message_id,
        time=message_id if moment is None else moment,
        sender=sender,
        text=text,
        attaches=[],
        chat_id=100,
        link=link,
    )


def _reply(message_id: int, text: str, sender: int = 8, chat_name: str | None = None):
    return SimpleNamespace(
        type="REPLY",
        chat_name=chat_name,
        message=SimpleNamespace(id=message_id, text=text, sender=sender, attaches=[]),
    )


def _telegram(message_id: int, text: str, reply_id: int | None, thread_id: int = 17):
    replied = None if reply_id is None else SimpleNamespace(message_id=reply_id)
    return SimpleNamespace(
        message_id=message_id,
        message_thread_id=thread_id,
        chat=SimpleNamespace(id=-100),
        text=text,
        caption=None,
        sticker=None,
        contact=None,
        photo=None,
        voice=None,
        video=None,
        video_note=None,
        animation=None,
        audio=None,
        document=None,
        reply_to_message=replied,
    )


async def test_known_reply_uses_reply_parameters_in_the_same_topic() -> None:
    bridge, links, bot = _bridge()
    client = _client()
    assert await bridge.forward_max_message(1, client, _message(10, "оригинал")) is True
    reply = _message(11, "и я", link=_reply(10, "оригинал"))
    assert await bridge.forward_max_message(1, client, reply) is True
    assert "reply_parameters" not in bot.sent[0]
    params = bot.sent[1]["reply_parameters"]
    assert params.message_id == bot.ids[0]
    assert params.allow_sending_without_reply is True
    assert "reply_to_message_id" not in bot.sent[1]
    assert bot.sent[1]["message_thread_id"] == 17
    assert links.pairs[1][0] == 11


async def test_unknown_reply_is_a_quote_and_not_a_telegram_link() -> None:
    bridge, _links, bot = _bridge()
    message = _message(12, "ответ", link=_reply(99, "было давно", sender=8))
    assert await bridge.forward_max_message(1, _client(), message) is True
    assert "reply_parameters" not in bot.sent[0]
    assert bot.sent[0]["text"].startswith("↩ Аня: было давно")
    assert "ответ" in bot.sent[0]["text"]


async def test_reply_to_my_outgoing_message_links_the_topic_copy() -> None:
    bridge, links, bot = _bridge()
    links.pairs.append((30, -100, 700, MessageDirection.OUTGOING))
    message = _message(31, "на твоё", link=_reply(30, "я написал", sender=7))
    assert await bridge.forward_max_message(1, _client(), message) is True
    assert bot.sent[0]["reply_parameters"].message_id == 700
    assert "↩" not in bot.sent[0]["text"]


async def test_reply_to_a_mini_app_echo_uses_the_posted_copy() -> None:
    bridge, links, bot = _bridge()
    client = _client()
    own = _message(20, "из приложения", sender=7)
    assert await bridge.forward_max_message(1, client, own) is True
    assert links.pairs[0][3] == MessageDirection.INCOMING
    answer = _message(21, "вижу", link=_reply(20, "из приложения", sender=7))
    assert await bridge.forward_max_message(1, client, answer) is True
    assert bot.sent[1]["reply_parameters"].message_id == bot.ids[0]


async def test_pair_from_another_telegram_chat_is_not_used() -> None:
    bridge, links, bot = _bridge()
    links.pairs.append((30, 5, 700, MessageDirection.OUTGOING))
    message = _message(31, "сюда", link=_reply(30, "там"))
    assert await bridge.forward_max_message(1, _client(), message) is True
    assert "reply_parameters" not in bot.sent[0]
    assert bot.sent[0]["text"].startswith("↩ Аня: там")


async def test_forward_is_not_a_reply() -> None:
    bridge, _links, bot = _bridge()
    link = SimpleNamespace(
        type="FORWARD",
        chat_name="Канал",
        message=SimpleNamespace(id=3, text="чужое", sender=1, attaches=[]),
    )
    assert await bridge.forward_max_message(1, _client(), _message(14, "смотри", link=link)) is True
    assert "reply_parameters" not in bot.sent[0]
    assert not bot.sent[0]["text"].startswith("↩")


async def test_missing_reply_target_falls_back_to_a_quote_in_the_topic() -> None:
    bridge, links, bot = _bridge(bot=_Bot(reject_reply=True))
    links.pairs.append((10, -100, 700, MessageDirection.INCOMING))
    message = _message(11, "ещё раз", link=_reply(10, "оригинал"))
    assert await bridge.forward_max_message(1, _client(), message) is True
    assert len(bot.sent) == 1
    assert "reply_parameters" not in bot.sent[0]
    assert bot.sent[0]["chat_id"] == -100
    assert bot.sent[0]["text"].startswith("↩ Аня: оригинал")
    assert bot.sent[0]["message_thread_id"] == 17


async def test_history_import_links_a_reply_to_the_original(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(bridge_module, "HISTORY_IMPORT_SEND_DELAY_SECONDS", 0)
    bridge, _links, bot = _bridge()
    client = _client()
    history = [
        _message(11, "позже", link=_reply(10, "сначала"), moment=2),
        _message(10, "сначала", moment=1),
    ]

    async def fetch_history(chat_id, backward=40, from_time=None):
        del chat_id, backward, from_time
        return history

    client.fetch_history = fetch_history
    chat = client.chats[0]
    loaded, delivered, target = await bridge._import_recent(
        1,
        client,
        chat,
        9,
        7,
        track_cursor=True,
    )
    assert loaded == 2
    assert delivered == 2
    assert "forum:-100:thread=17" in target
    assert [item["text"] for item in bot.sent] == ["сначала", "позже"]
    assert "reply_parameters" not in bot.sent[0]
    assert bot.sent[1]["reply_parameters"].message_id == bot.ids[0]


async def test_telegram_reply_is_sent_to_max_as_reply_to() -> None:
    bridge, links, _bot = _bridge()
    links.pairs.append((40, -100, 810, MessageDirection.INCOMING))
    sent: dict = {}

    class Client:
        async def send_message(self, chat_id, text=None, reply_to=None, attachments=None):
            sent["chat_id"] = chat_id
            sent["text"] = text
            sent["reply_to"] = reply_to
            sent["attachments"] = attachments
            return SimpleNamespace(id=41)

    await bridge.forward_telegram_message(
        Client(),
        1,
        100,
        _telegram(900, "отвечаю", 810),
    )
    assert sent == {
        "chat_id": 100,
        "text": "отвечаю",
        "reply_to": 40,
        "attachments": None,
    }
    assert links.pairs[-1][0] == 41
    assert links.pairs[-1][3] == MessageDirection.OUTGOING


async def test_telegram_reply_keeps_a_snowflake_id() -> None:
    snow = 117729962288508103
    bridge, links, _bot = _bridge()
    links.pairs.append((snow, -100, 810, MessageDirection.INCOMING))
    sent: dict = {}

    class Client:
        async def send_message(self, chat_id, text=None, reply_to=None, attachments=None):
            del chat_id, text, attachments
            sent["reply_to"] = reply_to
            return SimpleNamespace(id=41)

    await bridge.forward_telegram_message(Client(), 1, 100, _telegram(900, "отвечаю", 810))
    assert sent["reply_to"] == snow
    assert type(sent["reply_to"]) is int


async def test_telegram_reply_rejection_is_resent_with_a_quote() -> None:
    bridge, links, _bot = _bridge()
    links.pairs.append((40, -100, 810, MessageDirection.INCOMING))
    calls: list[tuple[str | None, int | None]] = []

    class Client:
        is_connected = True

        async def send_message(self, chat_id, text=None, reply_to=None, attachments=None):
            del chat_id, attachments
            calls.append((text, reply_to))
            if reply_to is not None:
                raise ApiError(
                    opcode=64,
                    error="proto.payload",
                    message="Expected number at 96",
                )
            return SimpleNamespace(id=41)

    message = _telegram(900, "отвечаю", 810)
    message.reply_to_message.text = "было"
    message.reply_to_message.from_user = SimpleNamespace(full_name="Аня", first_name="Аня")
    await bridge.forward_telegram_message(Client(), 1, 100, message)
    assert calls == [("отвечаю", 40), ("↩ Аня: было\nотвечаю", None)]
    assert links.pairs[-1][0] == 41


async def test_reply_to_my_own_telegram_message_uses_its_max_id() -> None:
    bridge, links, _bot = _bridge()
    links.pairs.append((42, -100, 820, MessageDirection.OUTGOING))
    seen: dict = {}

    class Client:
        async def send_message(self, chat_id, text=None, reply_to=None, attachments=None):
            del chat_id, text, attachments
            seen["reply_to"] = reply_to
            return SimpleNamespace(id=43)

    await bridge.forward_telegram_message(Client(), 1, 100, _telegram(901, "уточню", 820))
    assert seen["reply_to"] == 42


async def test_topic_header_is_not_a_max_reply() -> None:
    bridge, _links, _bot = _bridge()
    seen: dict = {}

    class Client:
        async def send_message(self, chat_id, text=None, reply_to=None, attachments=None):
            del chat_id, text, attachments
            seen["reply_to"] = reply_to
            return SimpleNamespace(id=44)

    await bridge.forward_telegram_message(Client(), 1, 100, _telegram(902, "просто", 17))
    assert seen["reply_to"] is None


def test_pymax_reply_link_is_a_reply_to_message_id() -> None:
    link = ReplyLink(message_id=15)
    assert link.type == "REPLY"
    assert link.message_id == 15


def test_mini_app_quote_names_me_and_a_contact() -> None:
    own = present_message(
        _message(9, "ок", sender=8, link=_reply(4, "было", sender=7)),
        _client(),
        chat=None,
    )
    other = present_message(
        _message(10, "ок", sender=7, link=_reply(4, "было", sender=8)),
        _client(),
        chat=None,
    )
    assert own["reply"]["senderName"] == "Вы"
    assert own["reply"]["messageId"] == "4"
    assert other["reply"]["senderName"] == "Аня"
    assert other["reply"]["text"] == "было"


async def test_mini_app_send_passes_reply_to_pymax(tmp_path) -> None:
    seen: dict = {}

    class Client:
        me = SimpleNamespace(contact=SimpleNamespace(id=7))
        contacts: list = []
        chats: list = []

        async def send_message(self, chat_id, text=None, reply_to=None, attachments=None):
            seen["reply_to"] = reply_to
            seen["text"] = text
            seen["chat_id"] = chat_id
            seen["attachments"] = attachments
            return _message(50, text or "", sender=7)

    class Run:
        def __init__(self) -> None:
            self.lock = asyncio.Lock()
            self.client = Client()

    run = Run()

    class Manager:
        def ready_run(self, telegram_id):
            del telegram_id
            return run

    service = MiniAppService(None, Manager(), None, None, MediaCache(str(tmp_path)))
    body = await service.send(5, 100, "ответ", 4, [], None, None)
    assert seen == {
        "reply_to": 4,
        "text": "ответ",
        "chat_id": 100,
        "attachments": None,
    }
    assert body["id"] == "50"
    assert body["text"] == "ответ"


async def test_mini_app_reply_rejection_keeps_the_text(tmp_path) -> None:
    calls: list[tuple[str | None, int | None]] = []

    class Client:
        is_connected = True
        me = SimpleNamespace(contact=SimpleNamespace(id=7))
        contacts = [
            SimpleNamespace(
                id=8,
                names=[SimpleNamespace(name="Аня", first_name=None, last_name=None)],
                options=[],
            )
        ]
        chats: list = []

        async def get_message(self, chat_id, message_id):
            del chat_id
            return _message(message_id, "было", sender=8)

        async def send_message(self, chat_id, text=None, reply_to=None, attachments=None):
            del chat_id, attachments
            calls.append((text, reply_to))
            if reply_to is not None:
                raise ApiError(opcode=64, error="proto.payload", message="Expected number at 96")
            return _message(51, text or "", sender=7)

    class Run:
        def __init__(self) -> None:
            self.lock = asyncio.Lock()
            self.client = Client()

    class Manager:
        def ready_run(self, telegram_id):
            del telegram_id
            return Run()

    service = MiniAppService(None, Manager(), None, None, MediaCache(str(tmp_path)))
    body = await service.send(5, 100, "ответ", 4, [], None, None)
    assert calls == [("ответ", 4), ("↩ Аня: было\nответ", None)]
    assert body["text"].startswith("↩ Аня: было")


_SNOW = 117729962288508103


class _Upload:
    """Файл формы без FastAPI."""

    def __init__(self, name: str, mime: str, payload: bytes) -> None:
        self.filename = name
        self.content_type = mime
        self._payload = payload

    async def read(self) -> bytes:
        return self._payload


def _desk(bridge: Bridge, client: object, tmp_path) -> MiniAppService:
    """Mini App на живом мосте. account_id есть, как у настоящего прогона."""

    class Run:
        def __init__(self) -> None:
            self.lock = asyncio.Lock()
            self.client = client
            self.account_id = 1

    class Manager:
        def ready_run(self, telegram_id: int):
            del telegram_id
            return Run()

    return MiniAppService(None, Manager(), bridge, None, MediaCache(str(tmp_path)))


def _sender(returned: object):
    """Клиент, который отдаёт уже принятое MAX сообщение."""

    client = _client()

    async def send_message(chat_id, text=None, reply_to=None, attachments=None):
        del chat_id, text, reply_to, attachments
        return returned

    client.send_message = send_message
    client.is_connected = True
    return client


async def test_mini_app_send_lands_in_the_topic_and_is_not_repeated(
    tmp_path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Ответ opcode 64 сам кладётся в тему. Повторный кадр и догон не дублируют."""
    caplog.set_level(logging.INFO, logger="max_bridge")
    bridge, links, bot = _bridge()
    sent = _message(str(_SNOW), "привет", sender=str(7))
    sent.chat_id = str(100)
    client = _sender(sent)
    service = _desk(bridge, client, tmp_path)
    body = await service.send(5, 100, "привет", None, [], None, None)
    assert body["id"] == str(_SNOW)
    assert body["own"] is True
    assert len(bot.sent) == 1
    assert bot.sent[0]["text"] == "Вы:\nпривет"
    assert bot.sent[0]["chat_id"] == -100
    assert bot.sent[0]["message_thread_id"] == 17
    assert "reply_parameters" not in bot.sent[0]
    assert links.pairs[-1][0] == _SNOW
    assert type(links.pairs[-1][0]) is int
    assert links.pairs[-1][3] == MessageDirection.INCOMING
    assert (
        "[Bridge] событие decision=delivered reason=webapp_own "
        f"chat=100 max_message={_SNOW} target=forum:-100:thread=17"
    ) in caplog.text
    echo = _message(_SNOW, "привет", sender=7)
    assert await bridge.forward_max_message(1, client, echo) is True
    assert (
        await bridge.forward_max_message(
            1,
            client,
            _message(str(_SNOW), "привет", sender="7"),
            history_import=True,
        )
        is True
    )
    assert len(bot.sent) == 1


async def test_mini_app_reply_uses_reply_parameters_when_the_target_is_paired(tmp_path) -> None:
    bridge, links, bot = _bridge()
    links.pairs.append((30, -100, 700, MessageDirection.OUTGOING))
    link = _reply(30, "я написал", sender=7)
    link.message.id = str(30)
    returned = _message(51, "ответ", sender=7, link=link)
    service = _desk(bridge, _sender(returned), tmp_path)
    await service.send(5, 100, "ответ", 30, [], None, None)
    assert bot.sent[0]["text"] == "Вы:\nответ"
    assert bot.sent[0]["reply_parameters"].message_id == 700
    assert "↩" not in bot.sent[0]["text"]


async def test_mini_app_reply_without_a_pair_keeps_the_quote(tmp_path) -> None:
    bridge, _links, bot = _bridge()
    returned = _message(52, "ответ", sender=7, link=_reply(99, "было давно", sender=8))
    service = _desk(bridge, _sender(returned), tmp_path)
    await service.send(5, 100, "ответ", 99, [], None, None)
    assert "reply_parameters" not in bot.sent[0]
    text = bot.sent[0]["text"]
    assert text.startswith("↩ Аня: было давно")
    assert "Вы:" in text
    assert text.endswith("ответ")


async def test_mini_app_file_and_voice_also_land_in_the_topic(tmp_path) -> None:
    """Текст, файл и голосовое проходят одной отправкой и попадают в тему."""
    bridge, _links, bot = _bridge()
    seen: dict = {}

    client = _client()

    async def send_message(chat_id, text=None, reply_to=None, attachments=None):
        del chat_id, reply_to
        seen["text"] = text
        seen["count"] = len(attachments or [])
        return _message(60, text or "", sender=7)

    client.send_message = send_message
    client.is_connected = True
    service = _desk(bridge, client, tmp_path)
    upload = _Upload("shot.png", "image/png", b"\x89PNG\r\n\x1a\nxxxx")
    voice = _Upload("voice.ogg", "audio/ogg", b"OggSbody")
    body = await service.send(5, 100, "смотри", None, [upload], voice, 1200)
    assert body["text"] == "смотри"
    assert seen["text"] == "смотри"
    assert seen["count"] == 2
    assert bot.sent[0]["text"] == "Вы:\nсмотри"
    assert bot.sent[0]["message_thread_id"] == 17


async def test_mini_app_stays_quiet_when_no_forum_is_bound(tmp_path) -> None:
    class Quiet(_Links):
        async def get_user_by_id(self, user_id):
            del user_id
            return SimpleNamespace(id=3, forum_chat_id=None, telegram_id=5)

    bridge, links, bot = _bridge(Quiet())
    service = _desk(bridge, _sender(_message(40, "тихо", sender=7)), tmp_path)
    body = await service.send(5, 100, "тихо", None, [], None, None)
    assert body["text"] == "тихо"
    assert bot.sent == []
    assert links.pairs == []
    assert links.row.last_sync_message_id == 40


async def test_topic_delivery_failure_does_not_fail_the_mini_app_send(tmp_path) -> None:
    bridge, links, bot = _bridge()

    async def broken(**kwargs):
        del kwargs
        raise RuntimeError("telegram down")

    bot.send_message = broken
    service = _desk(bridge, _sender(_message(61, "привет", sender=7)), tmp_path)
    body = await service.send(5, 100, "привет", None, [], None, None)
    assert body["id"] == "61"
    assert body["text"] == "привет"
    assert links.pairs == []


async def test_topic_send_waits_for_reconnect_then_posts_once() -> None:
    bridge, links, bot = _bridge()
    state = {"ready": False, "calls": 0}

    class Client:
        @property
        def _app(self) -> object:
            return SimpleNamespace(
                started=state["ready"],
                connection=SimpleNamespace(is_open=state["ready"]),
            )

        async def send_message(self, chat_id, text=None, reply_to=None, attachments=None):
            del chat_id, text, reply_to, attachments
            state["calls"] += 1
            return SimpleNamespace(id=41)

    async def heal() -> None:
        await asyncio.sleep(0.05)
        state["ready"] = True

    asyncio.create_task(heal())
    await bridge.forward_telegram_message(Client(), 1, 100, _telegram(900, "из темы", None))
    assert state["calls"] == 1
    assert links.pairs[-1][0] == 41
    assert bot.sent == []


async def test_topic_send_failure_replies_that_it_was_not_delivered(monkeypatch) -> None:
    bridge, links, _bot = _bridge()
    answers: list[str] = []

    async def never_ready(client, timeout=30.0):
        del client, timeout
        return False

    monkeypatch.setattr(
        "app.max_runtime.reply_wire.wait_max_session_before_send",
        never_ready,
    )

    class Client:
        async def send_message(self, chat_id, text=None, reply_to=None, attachments=None):
            del chat_id, text, reply_to, attachments
            raise AssertionError("отправка не должна вызываться без сессии")

    message = _telegram(900, "из темы", None)

    async def answer(text: str):
        answers.append(text)

    message.answer = answer
    await bridge.forward_telegram_message(Client(), 1, 100, message)
    assert answers == ["Сообщение не доставлено в MAX. Попробуйте ещё раз."]
    assert links.pairs == []


async def test_message_from_the_topic_is_not_posted_back() -> None:
    """Ответ из темы уже лежит в Telegram. Эхо и строковый id его не копируют."""
    bridge, links, bot = _bridge()

    class Client:
        async def send_message(self, chat_id, text=None, reply_to=None, attachments=None):
            del chat_id, text, reply_to, attachments
            return SimpleNamespace(id=str(41))

    await bridge.forward_telegram_message(Client(), 1, 100, _telegram(900, "из темы", None))
    assert bot.sent == []
    assert links.pairs[-1][0] == 41
    assert type(links.pairs[-1][0]) is int
    assert links.pairs[-1][3] == MessageDirection.OUTGOING
    echo = _message(str(41), "из темы", sender=str(7))
    assert await bridge.forward_max_message(1, _client(), echo) is True
    assert bot.sent == []


async def test_mini_app_send_waits_for_reconnect(tmp_path) -> None:
    bridge, _links, _bot = _bridge()
    state = {"ready": False, "calls": 0}

    client = _client()

    client._app = SimpleNamespace(
        started=False,
        connection=SimpleNamespace(is_open=False),
    )

    async def send_message(chat_id, text=None, reply_to=None, attachments=None):
        del chat_id, reply_to, attachments
        state["calls"] += 1
        return _message(70, text or "", sender=7)

    client.send_message = send_message

    async def heal() -> None:
        await asyncio.sleep(0.05)
        client._app.started = True
        client._app.connection.is_open = True

    asyncio.create_task(heal())
    service = _desk(bridge, client, tmp_path)
    body = await service.send(5, 100, "подожди", None, [], None, None)
    assert body["text"] == "подожди"
    assert state["calls"] == 1


async def test_mini_app_send_failure_is_send_failed(tmp_path, monkeypatch) -> None:
    bridge, _links, _bot = _bridge()

    async def never_ready(client, timeout=30.0):
        del client, timeout
        return False

    monkeypatch.setattr(
        "app.max_runtime.reply_wire.wait_max_session_before_send",
        never_ready,
    )
    client = _sender(_message(71, "нет", sender=7))
    service = _desk(bridge, client, tmp_path)
    with pytest.raises(WebAppError) as caught:
        await service.send(5, 100, "нет", None, [], None, None)
    assert caught.value.status == 502
    assert caught.value.detail == "send_failed"


async def test_forward_get_users_retries_after_disconnect() -> None:
    calls = {"count": 0}
    client = SimpleNamespace(
        contacts=[],
        me=SimpleNamespace(contact=SimpleNamespace(id=7)),
        _app=SimpleNamespace(
            started=True,
            connection=SimpleNamespace(is_open=True),
        ),
        _bridge_run=SimpleNamespace(max_request_sem=asyncio.Semaphore(4)),
    )
    client._bridge_run.client = client

    async def get_users(ids: list[int]):
        calls["count"] += 1
        if calls["count"] == 1:
            client._app.connection.is_open = False
            client._app.started = False

            async def heal() -> None:
                await asyncio.sleep(0.05)
                client._app.started = True
                client._app.connection.is_open = True

            asyncio.create_task(heal())
            raise ConnectionError("Not connected to the server")
        return [
            SimpleNamespace(
                id=ids[0],
                names=[SimpleNamespace(name="Оля", first_name=None, last_name=None)],
            )
        ]

    client.get_users = get_users
    service = MiniAppService(None, None, None, None, None)
    forwarded = SimpleNamespace(
        link=SimpleNamespace(
            type=LinkType.FORWARD,
            message=SimpleNamespace(sender=42, link=None),
        )
    )
    await service._ensure_forward_senders(client, [forwarded])
    assert calls["count"] == 2
    assert client.contacts[0].id == 42
