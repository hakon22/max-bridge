"""Смена имени и аватара: сырой кадр PyMax, TTL и переименование темы."""

import asyncio
from types import SimpleNamespace

from pymax.protocol import Opcode

from app.config import Settings
from app.delivery.bridge import Bridge, _person_name
from app.media_cache import MediaCache
from app.webapp.profiles import (
    ProfileRefresher,
    is_profile_notice,
    users_from_payload,
)


def _user(user_id: int, name: str, avatar: str | None = None):
    return SimpleNamespace(
        id=user_id,
        names=[SimpleNamespace(name=name, first_name=None, last_name=None)],
        options=[],
        base_url=avatar,
        base_raw_url=avatar,
        photo_id=3 if avatar else None,
    )


def _dialog():
    return SimpleNamespace(
        id=10,
        title=None,
        type=SimpleNamespace(value="DIALOG"),
        participants={7: 1, 8: 1},
        options=None,
        base_icon_url=None,
        base_raw_icon_url=None,
    )


class _Client:
    def __init__(self, peer) -> None:
        self.me = SimpleNamespace(contact=SimpleNamespace(id=7, names=[]))
        self.contacts = [peer]
        self.chats = [_dialog()]
        self.calls = 0

    async def fetch_users(self, ids: list[int]):
        self.calls += 1
        assert 8 in ids
        return list(self.contacts)


class _Run:
    def __init__(self, client: _Client) -> None:
        self.account_id = 1
        self.telegram_id = 77
        self.client = client
        self.lock = asyncio.Lock()


class _Repo:
    def __init__(self, title: str) -> None:
        self.title = title

    async def list_account_chats(self, account_id: int):
        del account_id
        return [SimpleNamespace(max_chat_id=10, title=self.title)]


class _Bridge:
    def __init__(self) -> None:
        self.titles: list[tuple] = []

    async def refresh_topic_title(self, account_id, chat_id, title, chat_type):
        self.titles.append((account_id, chat_id, title, chat_type))


class _Hub:
    def __init__(self) -> None:
        self.events: list[tuple] = []

    async def publish(self, telegram_id: int, payload: dict) -> None:
        self.events.append((telegram_id, payload))


def _clock(box: dict):
    def now() -> float:
        return box["t"]

    return now


def test_contact_notice_is_opcode_131_or_159() -> None:
    assert is_profile_notice(SimpleNamespace(opcode=int(Opcode.NOTIF_CONTACT)))
    assert is_profile_notice(SimpleNamespace(opcode=int(Opcode.NOTIF_PROFILE)))
    assert is_profile_notice(SimpleNamespace(opcode=131))
    assert not is_profile_notice(SimpleNamespace(opcode=128))
    assert not is_profile_notice(SimpleNamespace(opcode="нет"))


def test_contact_payload_keeps_the_new_name_and_avatar() -> None:
    users = users_from_payload(
        {
            "contact": {
                "id": 5,
                "names": [{"name": "Новое имя"}],
                "baseUrl": "https://cdn.example/a.jpg",
                "photoId": 9,
            }
        }
    )
    assert len(users) == 1
    assert users[0].id == 5
    assert _person_name(users[0]) == "Новое имя"
    assert users[0].base_url == "https://cdn.example/a.jpg"


async def test_first_refresh_renames_when_the_database_title_is_stale() -> None:
    client = _Client(_user(8, "Мария"))
    bridge = _Bridge()
    hub = _Hub()
    refresher = ProfileRefresher(bridge, hub, clock=_clock({"t": 0.0}))
    changes = await refresher.sync(_Run(client), _Repo("Анна"))
    assert [change.face.title for change in changes] == ["Мария"]
    assert bridge.titles == [(1, 10, "Мария", "DIALOG")]
    assert hub.events[0][0] == 77
    assert hub.events[0][1]["title"] == "Мария"
    assert client.calls == 1


async def test_refresh_skips_fetch_until_the_ttl_passes() -> None:
    clock = {"t": 0.0}
    client = _Client(_user(8, "Анна"))
    refresher = ProfileRefresher(_Bridge(), _Hub(), clock=_clock(clock), ttl=90)
    run = _Run(client)
    repo = _Repo("Анна")
    await refresher.sync(run, repo)
    clock["t"] = 10
    await refresher.sync(run, repo)
    assert client.calls == 1
    clock["t"] = 100
    await refresher.sync(run, repo)
    assert client.calls == 2


async def test_raw_contact_frame_renames_even_inside_the_ttl() -> None:
    clock = {"t": 0.0}
    client = _Client(_user(8, "Анна"))
    bridge = _Bridge()
    hub = _Hub()
    refresher = ProfileRefresher(bridge, hub, clock=_clock(clock), ttl=90)
    run = _Run(client)
    repo = _Repo("Анна")
    await refresher.sync(run, repo)
    assert bridge.titles == []

    client.contacts = [_user(8, "Мария", "https://cdn.example/new.jpg")]
    frame = SimpleNamespace(
        opcode=131,
        payload={
            "contact": {
                "id": 8,
                "names": [{"name": "Мария"}],
                "baseUrl": "https://cdn.example/new.jpg",
                "photoId": 4,
            }
        },
    )
    changes = await refresher.ingest_frame(run, frame, repo)
    assert [change.face.title for change in changes] == ["Мария"]
    assert any(change.avatar_changed for change in changes)
    assert bridge.titles == [(1, 10, "Мария", "DIALOG")]
    assert hub.events[-1][1]["type"] == "profile"
    assert hub.events[-1][1]["hasAvatar"] is True
    assert client.calls == 1


async def test_failed_rename_is_retried_on_the_next_sync() -> None:
    clock = {"t": 0.0}
    client = _Client(_user(8, "Мария"))
    repo = _Repo("Анна")

    class Broken:
        def __init__(self) -> None:
            self.calls = 0

        async def refresh_topic_title(self, account_id, chat_id, title, chat_type):
            del account_id, chat_id, title, chat_type
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("telegram")

    bridge = Broken()
    refresher = ProfileRefresher(bridge, _Hub(), clock=_clock(clock), ttl=90)
    run = _Run(client)
    await refresher.sync(run, repo)
    assert bridge.calls == 1
    clock["t"] = 100
    await refresher.sync(run, repo)
    assert bridge.calls == 2


async def test_refresh_topic_title_edits_the_forum_topic(tmp_path) -> None:
    class Repo:
        async def get_max_account(self, account_id: int):
            del account_id
            return SimpleNamespace(user_id=2)

        async def get_user_by_id(self, user_id: int):
            del user_id
            return SimpleNamespace(forum_chat_id=-100)

        async def get_or_create_chat(self, account_id, chat_id, title, chat_type):
            del account_id, chat_id, chat_type
            return SimpleNamespace(id=3, telegram_topic_id=17, title=title)

    class Bot:
        def __init__(self) -> None:
            self.edits: list[tuple] = []

        async def edit_forum_topic(self, chat_id: int, topic_id: int, name: str | None = None):
            self.edits.append((chat_id, topic_id, name))

    settings = Settings(
        database_url="postgresql://localhost/max_bridge",
        telegram_admin_id=5,
        _env_file=None,
    )
    bot = Bot()
    bridge = Bridge(Repo(), bot, settings, MediaCache(str(tmp_path)))
    await bridge.refresh_topic_title(1, 10, "Мария", "DIALOG")
    assert bot.edits == [(-100, 17, "Мария")]


async def test_refresh_topic_title_does_not_create_a_missing_topic(tmp_path) -> None:
    class Repo:
        async def get_max_account(self, account_id: int):
            del account_id
            return SimpleNamespace(user_id=2)

        async def get_user_by_id(self, user_id: int):
            del user_id
            return SimpleNamespace(forum_chat_id=-100)

        async def get_or_create_chat(self, account_id, chat_id, title, chat_type):
            del account_id, chat_id, chat_type, title
            return SimpleNamespace(id=3, telegram_topic_id=None, title="Мария")

    class Bot:
        def __init__(self) -> None:
            self.edits: list[tuple] = []

        async def edit_forum_topic(self, chat_id: int, topic_id: int, name: str | None = None):
            self.edits.append((chat_id, topic_id, name))

    settings = Settings(
        database_url="postgresql://localhost/max_bridge",
        telegram_admin_id=5,
        _env_file=None,
    )
    bot = Bot()
    bridge = Bridge(Repo(), bot, settings, MediaCache(str(tmp_path)))
    await bridge.refresh_topic_title(1, 10, "Мария", "DIALOG")
    assert bot.edits == []
