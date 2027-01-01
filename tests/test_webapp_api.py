"""HTTP Mini App: подпись, белый список и чужие чаты не видны."""

import asyncio
import hashlib
import hmac
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest
from aiogram.exceptions import TelegramBadRequest
from fastapi.testclient import TestClient

from app.bot.handlers import PrivateHandlers
from app.bot.keyboards import app_open_keyboard
from app.bot.setup import setup_bot_commands, user_commands
from app.config import Settings
from app.constants import HISTORY_UI_PAGE_SIZE
from app.init_data import validate_init_data
from app.main import create_app
from app.media_cache import MediaCache
from app.webapp.present import present_message
from app.webapp.service import MiniAppService

TOKEN = "123456:TEST_TOKEN"
NOW_MS = 1_700_000_000_000


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": "postgresql://localhost/max_bridge",
        "telegram_bot_token": TOKEN,
        "telegram_admin_id": 5,
        "session_encryption_key": "",
        "init_data_max_age_seconds": 1800,
        "_env_file": None,
    }
    values.update(overrides)
    return Settings(**values)


def _signed(user_id: int) -> str:
    pairs = {
        "auth_date": str(NOW_MS // 1000),
        "user": json.dumps({"id": user_id, "first_name": "Ann"}, separators=(",", ":")),
    }
    data_check = "\n".join(f"{key}={pairs[key]}" for key in sorted(pairs))
    secret = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    digest = hmac.new(secret, data_check.encode(), hashlib.sha256).hexdigest()
    return urlencode({**pairs, "hash": digest})


def _validate_at_fixed_time(init_data_raw, bot_token, max_age_seconds, now_ms=None):
    del now_ms
    return validate_init_data(init_data_raw, bot_token, max_age_seconds, now_ms=NOW_MS)


class Members:
    """Белый список без базы."""

    def __init__(self, allowed: set[int]) -> None:
        self._allowed = allowed

    async def is_active_member(self, telegram_id: int) -> bool:
        return telegram_id in self._allowed

    async def save_profile(self, *args, **kwargs) -> None:
        return None

    async def take_pending_invite(self, username_lower: str):  # noqa: ARG002
        return None

    async def allow_user(self, telegram_id: int):  # noqa: ARG002
        return None


class Desk:
    """Подмена MAX: отдаёт чаты только тому id, который попросил маршрут."""

    def __init__(self, avatar: Path | None = None) -> None:
        self.seen: list[int] = []
        self.sent: tuple | None = None
        self.avatar = avatar

    async def chats(self, telegram_id: int, *, force: bool = False) -> dict:
        del force
        self.seen.append(telegram_id)
        if telegram_id != 77:
            return {"me": {"id": 0, "name": ""}, "folders": [], "chats": []}
        return {
            "me": {"id": 5, "name": "Я"},
            "folders": [{"id": "all", "title": "Все", "chatIds": None}],
            "chats": [
                {
                    "id": 9,
                    "title": "Анна",
                    "type": "DIALOG",
                    "preview": "привет",
                    "time": NOW_MS,
                    "unread": 1,
                    "muted": False,
                    "hasAvatar": True,
                    "avatarVersion": "abc",
                }
            ],
        }

    async def search_messages(
        self,
        telegram_id: int,
        query: str,
        *,
        chat_id: int | None = None,
        before_ms: int | None = None,
        before_id: int | None = None,
        limit: int | None = None,
    ) -> dict:
        self.search = (telegram_id, query, chat_id, before_ms, before_id, limit)
        return {
            "hits": [
                {
                    "chatId": "9",
                    "messageId": "4",
                    "time": NOW_MS,
                    "text": query,
                    "snippet": query,
                    "chatTitle": "Анна",
                    "hasAvatar": False,
                    "avatarVersion": "",
                }
            ],
            "total": 1,
            "hasMore": False,
        }

    async def messages(
        self,
        telegram_id: int,
        chat_id: int,
        before: int | None,
        around: int | None = None,
    ) -> dict:
        del telegram_id, before
        return {
            "messages": [{"id": 1, "chatId": chat_id, "text": "привет", "own": False}],
            "hasMore": False,
        }

    async def edit(self, telegram_id, chat_id, message_id, text):
        self.edited = (telegram_id, chat_id, message_id, text)
        return {
            "id": str(message_id),
            "chatId": str(chat_id),
            "text": text,
            "own": True,
            "edited": True,
        }

    async def delete(self, telegram_id, chat_id, message_id, for_me):
        self.deleted = (telegram_id, chat_id, message_id, for_me)
        return {"ok": True}

    async def send(self, telegram_id, chat_id, text, reply_to, files, voice, voice_duration):
        self.sent = (
            telegram_id,
            chat_id,
            text,
            reply_to,
            len(files),
            voice is not None,
            voice_duration,
        )
        return {"id": 2, "chatId": chat_id, "text": text, "own": True, "attachments": []}

    async def mark_read(self, telegram_id: int, chat_id: int, message_id: int) -> dict:
        del telegram_id
        self.read = (chat_id, message_id)
        return {"ok": True}

    async def reactions_catalog(self, telegram_id: int, chat_id: int) -> dict:
        del telegram_id
        self.reactions_chat = chat_id
        return {"emoji": ["👍", "❤️"]}

    async def set_reaction(
        self,
        telegram_id: int,
        chat_id: int,
        message_id: int,
        emoji: str | None,
        *,
        current_mine: str | None = None,
    ) -> dict:
        del telegram_id
        self.reaction_set = (chat_id, message_id, emoji, current_mine)
        return {"reactions": {"chips": [{"emoji": emoji or "👍", "count": 1}], "mine": emoji}}

    async def open_avatar(self, telegram_id: int, kind: str, entity_id: int):
        if telegram_id != 77 or kind != "chat" or entity_id != 9 or self.avatar is None:
            return None
        return self.avatar

    async def open_media(
        self,
        telegram_id: int,
        chat_id: int,
        message_id: int,
        index: int,
        role: str,
    ):
        del telegram_id, chat_id, message_id, index, role
        return self.avatar


def _app(monkeypatch: pytest.MonkeyPatch, allowed: set[int], desk: Desk | None):
    monkeypatch.setattr("app.webapp.auth.validate_init_data", _validate_at_fixed_time)
    app = create_app(_settings(), start_runtime=False)
    app.state.repository = Members(allowed)
    app.state.webapp = desk
    return app


def test_chats_require_a_valid_signature(monkeypatch: pytest.MonkeyPatch) -> None:
    app = _app(monkeypatch, {77}, Desk())
    with TestClient(app) as client:
        missing = client.get("/api/chats")
        bad = client.get("/api/chats", headers={"X-Telegram-Init-Data": "auth_date=1&hash=dead"})
    assert missing.status_code == 401
    assert bad.status_code == 401


def test_stranger_is_forbidden_and_each_user_sees_only_his_chats(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    desk = Desk()
    app = _app(monkeypatch, {77}, desk)
    with TestClient(app) as client:
        own = client.get("/api/chats", headers={"X-Telegram-Init-Data": _signed(77)})
        other = client.get("/api/chats", headers={"X-Telegram-Init-Data": _signed(8)})
        stranger = client.get("/api/chats", headers={"X-Telegram-Init-Data": _signed(3)})
    assert own.status_code == 200
    assert own.json()["chats"][0]["title"] == "Анна"
    assert other.status_code == 403
    assert stranger.status_code == 403
    assert desk.seen == [77]


def test_search_uses_the_signed_user(monkeypatch: pytest.MonkeyPatch) -> None:
    desk = Desk()
    app = _app(monkeypatch, {77}, desk)
    with TestClient(app) as client:
        found = client.get(
            "/api/search?q=елка&chatId=9",
            headers={"X-Telegram-Init-Data": _signed(77)},
        )
        stranger = client.get(
            "/api/search?q=елка",
            headers={"X-Telegram-Init-Data": _signed(3)},
        )
    assert found.status_code == 200
    assert found.json()["hits"][0]["messageId"] == "4"
    assert desk.search[0] == 77
    assert stranger.status_code == 403


def test_reactions_routes_use_signed_user(monkeypatch: pytest.MonkeyPatch) -> None:
    desk = Desk()
    app = _app(monkeypatch, {77}, desk)
    with TestClient(app) as client:
        allowed = client.get(
            "/api/chats/9/reactions/allowed",
            headers={"X-Telegram-Init-Data": _signed(77)},
        )
        toggle = client.post(
            "/api/chats/9/messages/4/reactions",
            headers={"X-Telegram-Init-Data": _signed(77)},
            json={"emoji": "👍", "currentMine": None},
        )
    assert allowed.status_code == 200
    assert allowed.json()["emoji"] == ["👍", "❤️"]
    assert desk.reactions_chat == 9
    assert toggle.status_code == 200
    assert desk.reaction_set == (9, 4, "👍", None)


def test_send_uses_the_signed_user_not_a_body_field(monkeypatch: pytest.MonkeyPatch) -> None:
    desk = Desk()
    app = _app(monkeypatch, {77}, desk)
    with TestClient(app) as client:
        response = client.post(
            "/api/chats/9/messages",
            headers={"X-Telegram-Init-Data": _signed(77)},
            json={"text": "привет", "replyTo": 4, "telegramUserId": 3},
        )
    assert response.status_code == 200
    assert desk.sent is not None
    assert desk.sent[0] == 77
    assert desk.sent[1] == 9
    assert desk.sent[2] == "привет"
    assert desk.sent[3] == 4


def test_edit_and_delete_use_the_signed_user(monkeypatch: pytest.MonkeyPatch) -> None:
    desk = Desk()
    app = _app(monkeypatch, {77}, desk)
    with TestClient(app) as client:
        edited = client.patch(
            "/api/chats/9/messages/4",
            headers={"X-Telegram-Init-Data": _signed(77)},
            json={"text": "новый", "telegramUserId": 3},
        )
        removed = client.request(
            "DELETE",
            "/api/chats/9/messages/4",
            headers={"X-Telegram-Init-Data": _signed(77)},
            json={"forMe": True},
        )
    assert edited.status_code == 200
    assert edited.json()["edited"] is True
    assert desk.edited == (77, 9, 4, "новый")
    assert removed.status_code == 200
    assert desk.deleted == (77, 9, 4, True)


_SNOW = 117729962288508103


def test_snowflake_id_survives_api_json(monkeypatch: pytest.MonkeyPatch) -> None:
    class Snow(Desk):
        async def messages(
            self,
            telegram_id: int,
            chat_id: int,
            before: int | None,
            around: int | None = None,
        ) -> dict:
            del telegram_id, before
            client = SimpleNamespace(me=SimpleNamespace(contact=SimpleNamespace(id=7)), contacts=[])
            incoming = _snow_message(_SNOW, sender=8, reply_to=_SNOW - 7, reply_sender=7)
            outgoing = _snow_message(_SNOW + 3, sender=7, reply_to=_SNOW, reply_sender=7)
            return {
                "messages": [
                    present_message(incoming, client, None),
                    present_message(outgoing, client, None),
                ],
                "hasMore": False,
            }

    desk = Snow()
    app = _app(monkeypatch, {77}, desk)
    headers = {"X-Telegram-Init-Data": _signed(77)}
    with TestClient(app) as client:
        history = client.get("/api/chats/672229340/messages", headers=headers)
        sent = client.post(
            "/api/chats/672229340/messages",
            headers=headers,
            json={"text": "ответ", "replyTo": str(_SNOW)},
        )
        read = client.post(
            "/api/chats/672229340/read",
            headers=headers,
            json={"messageId": str(_SNOW)},
        )
    assert history.status_code == 200
    body = history.json()
    assert body["messages"][0]["id"] == str(_SNOW)
    assert body["messages"][0]["reply"]["messageId"] == str(_SNOW - 7)
    assert body["messages"][1]["reply"]["messageId"] == str(_SNOW)
    assert body["messages"][1]["reply"]["senderName"] == "Вы"
    assert isinstance(body["messages"][0]["id"], str)
    assert "117729962288508100" not in history.text
    assert sent.status_code == 200
    assert desk.sent is not None
    assert desk.sent[3] == _SNOW
    assert type(desk.sent[3]) is int
    assert read.status_code == 200
    assert desk.read == (672229340, _SNOW)


def _snow_message(message_id: int, sender: int, reply_to: int, reply_sender: int):
    return SimpleNamespace(
        id=message_id,
        chat_id=672229340,
        sender=sender,
        text="привет",
        time=1_700_000_000_000,
        status=None,
        attaches=[],
        link=SimpleNamespace(
            type="REPLY",
            chat_name=None,
            message=SimpleNamespace(
                id=reply_to,
                text="было",
                sender=reply_sender,
                attaches=[],
            ),
        ),
    )


def test_avatar_is_proxied_for_the_owner_only(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    picture = tmp_path / "face.jpg"
    picture.write_bytes(b"\xff\xd8\xff\xd9")
    desk = Desk(picture)
    app = _app(monkeypatch, {77, 8}, desk)
    with TestClient(app) as client:
        own = client.get("/api/avatars/chat/9", headers={"X-Telegram-Init-Data": _signed(77)})
        other = client.get("/api/avatars/chat/9", headers={"X-Telegram-Init-Data": _signed(8)})
    assert own.status_code == 200
    assert own.headers["content-type"].startswith("image/jpeg")
    assert own.content.startswith(b"\xff\xd8")
    assert other.status_code == 404


def test_unlinked_account_gets_409(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("app.webapp.auth.validate_init_data", _validate_at_fixed_time)

    class Idle:
        def ready_run(self, telegram_id: int):
            del telegram_id
            return None

        def alive_runs(self):
            return []

    app = create_app(_settings(), start_runtime=False)
    app.state.repository = Members({77})
    app.state.webapp = MiniAppService(
        Members({77}),
        Idle(),
        SimpleNamespace(),
        SimpleNamespace(),
        MediaCache(str(tmp_path)),
    )
    with TestClient(app) as client:
        response = client.get("/api/chats", headers={"X-Telegram-Init-Data": _signed(77)})
    assert response.status_code == 409
    assert response.json()["detail"] == "max_not_linked"


def test_dev_compose_does_not_start_postgres() -> None:
    text = Path("docker-compose.dev.yml").read_text(encoding="utf-8")
    makefile = Path("Makefile").read_text(encoding="utf-8")
    assert "postgres:" not in text
    assert "54329" not in text
    assert "\ndb:" not in makefile
    assert "make db" not in makefile


def test_app_keyboard_opens_fullscreen_by_a_plain_link() -> None:
    markup = app_open_keyboard("https://max.am-projects.ru", "@bridge_bot")
    assert len(markup.inline_keyboard) == 1
    button = markup.inline_keyboard[0][0]
    assert button.web_app is None
    assert button.url == "https://t.me/bridge_bot?startapp=chats&mode=fullscreen"


async def test_open_app_sends_the_https_button_and_the_plain_link() -> None:
    class Bot:
        async def get_me(self) -> SimpleNamespace:
            return SimpleNamespace(username="bridge_bot")

    class Message:
        def __init__(self) -> None:
            self.bot = Bot()
            self.markup = None

        async def answer(self, text: str, reply_markup: object = None) -> None:
            del text
            self.markup = reply_markup

    handler = PrivateHandlers(
        SimpleNamespace(settings=_settings(telegram_web_app_url="https://max.am-projects.ru"))
    )
    message = Message()
    await handler.open_app(message)
    button = message.markup.inline_keyboard[0][0]
    assert button.web_app is None
    assert button.url == "https://t.me/bridge_bot?startapp=chats&mode=fullscreen"


async def test_open_app_answers_with_text_when_telegram_rejects_the_button(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class Message:
        bot = None
        sent: list[str]

        def __init__(self) -> None:
            self.sent = []

        async def answer(self, text: str, reply_markup: object = None) -> None:
            if reply_markup is not None:
                raise TelegramBadRequest(SimpleNamespace(), "BUTTON_URL_INVALID")
            self.sent.append(text)

    handler = PrivateHandlers(
        SimpleNamespace(settings=_settings(telegram_web_app_url="https://max.am-projects.ru"))
    )
    message = Message()
    with caplog.at_level(logging.WARNING, logger="max_bridge"):
        await handler.open_app(message)
    assert message.sent == ["Кнопка чатов не отправилась. Откройте Mini App из меню бота."]
    assert any("кнопка чатов не отправилась" in record.message for record in caplog.records)


def test_fullscreen_link_is_skipped_without_a_username() -> None:
    markup = app_open_keyboard(" https://max.am-projects.ru ", None)
    assert len(markup.inline_keyboard) == 1
    button = markup.inline_keyboard[0][0]
    assert button.url is None
    assert button.web_app is not None
    assert button.web_app.url == "https://max.am-projects.ru"


def test_app_command_is_in_the_menu() -> None:
    commands = {item.command: item.description for item in user_commands()}
    assert commands["app"] == "Открыть чаты"


async def test_older_pages_come_from_max_and_do_not_enter_topics() -> None:
    asked: list[tuple] = []

    class Client:
        contacts: list = []
        chats: list = []
        me = SimpleNamespace(contact=SimpleNamespace(id=1))

        async def fetch_history(self, chat_id: int, backward: int = 40, from_time=None):
            asked.append((chat_id, backward, from_time))
            return [
                SimpleNamespace(
                    id=3,
                    time=1_700_000_000_000,
                    sender=2,
                    text="старое",
                    attaches=[],
                    chat_id=chat_id,
                    link=None,
                    status=None,
                )
            ]

    class Manager:
        def ready_run(self, telegram_id: int):
            del telegram_id
            return SimpleNamespace(client=Client(), lock=asyncio.Lock())

    class Bridge:
        def __init__(self) -> None:
            self.forwarded = 0

        async def forward_max_message(self, *args, **kwargs) -> bool:
            del args, kwargs
            self.forwarded += 1
            return True

    bridge = Bridge()
    service = MiniAppService(None, Manager(), bridge, None, None)
    fresh = await service.messages(1, 9, None)
    older = await service.messages(1, 9, 1_700_000_000_000)
    assert asked[0] == (9, HISTORY_UI_PAGE_SIZE, None)
    assert asked[1][0] == 9
    assert asked[1][1] == HISTORY_UI_PAGE_SIZE
    assert asked[1][2] is not None
    assert fresh["messages"][0]["text"] == "старое"
    assert older["hasMore"] is False
    assert bridge.forwarded == 0


async def test_messages_hydrates_forward_photo_without_proxy() -> None:
    from pymax.types.domain.enums import LinkType

    from app.webapp.media import clear_message_fetch_cache

    clear_message_fetch_cache()
    nested = SimpleNamespace(
        id=51,
        chat_id=200,
        sender=8,
        text="",
        attaches=[
            SimpleNamespace(
                type="PHOTO",
                base_url="",
                width=10,
                height=10,
            )
        ],
        link=None,
    )
    link = SimpleNamespace(type=LinkType.FORWARD, chat_id=200, chat_name="Татьяна", message=nested)
    envelope = SimpleNamespace(
        id=10,
        chat_id=9,
        time=NOW_MS,
        sender=8,
        text="",
        attaches=[],
        link=link,
        status=None,
    )
    get_requests: list[tuple[int, int]] = []

    async def fetch_get_message(chat_id: int, message_id: int):
        get_requests.append((chat_id, message_id))
        return SimpleNamespace(
            id=51,
            chat_id=200,
            attaches=[
                SimpleNamespace(
                    type="PHOTO",
                    base_url="https://cdn.example/history.jpg",
                    width=10,
                    height=10,
                )
            ],
            link=None,
        )

    class Client:
        contacts: list = []
        chats: list = []
        me = SimpleNamespace(contact=SimpleNamespace(id=1))
        get_message = staticmethod(fetch_get_message)

        async def fetch_history(self, chat_id: int, backward: int = 40, from_time=None):
            del backward, from_time
            envelope.chat_id = chat_id
            return [envelope]

    class Manager:
        def ready_run(self, telegram_id: int):
            del telegram_id
            return SimpleNamespace(client=Client(), lock=asyncio.Lock())

    service = MiniAppService(None, Manager(), None, None, None)
    body = await service.messages(1, 9, None)
    assert get_requests == [(200, 51)]
    forward = body["messages"][0]["forward"]
    assert forward["attachments"][0]["kind"] == "photo"
    assert forward["attachments"][0]["path"] == "/api/media/9/10/0?forward=0"
    assert "Фото недоступно" not in forward["text"]


async def test_menu_button_opens_the_mini_app_for_every_chat() -> None:
    class Bot:
        def __init__(self) -> None:
            self.menu = None

        async def set_my_commands(self, commands, scope=None) -> None:
            del commands, scope

        async def set_chat_menu_button(self, chat_id=None, menu_button=None) -> None:
            self.menu = (chat_id, menu_button.text, menu_button.web_app.url)

    bot = Bot()
    await setup_bot_commands(bot, _settings(telegram_web_app_url=" https://max.am-projects.ru "))
    assert bot.menu == (None, "Чаты", "https://max.am-projects.ru")

    quiet = Bot()
    await setup_bot_commands(quiet, _settings())
    assert quiet.menu is None
