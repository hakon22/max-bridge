"""Гидратация пересылок: без зависаний, изоляция кэша, live-путь."""

import asyncio
from types import SimpleNamespace

import pytest
from pymax.types.domain.enums import LinkType

from app.webapp.media import (
    _cached_get_message,
    clear_message_fetch_cache,
    forward_level_needs_hydration,
    hydrate_forward_attachments,
)
from app.webapp.present import forward_message_fetch_candidates
from app.webapp.service import MiniAppService


def _text_forward_envelope() -> SimpleNamespace:
    nested = SimpleNamespace(
        id=51,
        chat_id=200,
        text="только текст",
        attaches=[],
        link=None,
    )
    link = SimpleNamespace(type=LinkType.FORWARD, chat_id=200, message=nested)
    return SimpleNamespace(id=10, chat_id=3, link=link, attaches=[])


@pytest.mark.asyncio
async def test_text_forward_hydrate_finishes_quickly() -> None:
    clear_message_fetch_cache()
    envelope = _text_forward_envelope()
    assert forward_level_needs_hydration(envelope, 0) is False

    async def get_message(chat_id: int, message_id: int):
        raise AssertionError(f"MSG_GET не должен вызываться: {chat_id} {message_id}")

    client = SimpleNamespace(get_message=get_message)
    await asyncio.wait_for(
        hydrate_forward_attachments(client, envelope, cache_scope="t-text"),
        timeout=0.3,
    )


@pytest.mark.asyncio
async def test_message_fetch_cache_isolated_by_scope() -> None:
    clear_message_fetch_cache()
    calls: list[str] = []

    class ClientA:
        @staticmethod
        async def get_message(chat_id: int, message_id: int):
            calls.append("a")
            return SimpleNamespace(id=message_id, chat_id=chat_id, marker="a")

    class ClientB:
        @staticmethod
        async def get_message(chat_id: int, message_id: int):
            calls.append("b")
            return SimpleNamespace(id=message_id, chat_id=chat_id, marker="b")

    first = await _cached_get_message(ClientA(), "scope-a", 1, 2)
    second = await _cached_get_message(ClientB(), "scope-b", 1, 2)
    third = await _cached_get_message(ClientA(), "scope-a", 1, 2)
    assert calls == ["a", "b"]
    assert getattr(first, "marker", None) == "a"
    assert getattr(second, "marker", None) == "b"
    assert getattr(third, "marker", None) == "a"
    assert first is not second


def test_fetch_candidates_negative_channel_source() -> None:
    nested = SimpleNamespace(id=51, chat_id=None, attaches=[])
    link = SimpleNamespace(
        type=LinkType.FORWARD,
        chat_id=-69110159553957,
        chat_name=None,
        message=nested,
    )
    envelope = SimpleNamespace(id=10, chat_id=3, link=link, attaches=[])
    assert forward_message_fetch_candidates(envelope, 0) == [
        (-69110159553957, 51),
        (3, 10),
    ]


@pytest.mark.asyncio
async def test_history_page_survives_msg_get_failure() -> None:
    from app.webapp.media import clear_message_fetch_cache

    clear_message_fetch_cache()
    nested = SimpleNamespace(
        id=51,
        chat_id=200,
        text="",
        attaches=[SimpleNamespace(type="PHOTO", base_url="", width=1, height=1)],
        link=None,
    )
    link = SimpleNamespace(type=LinkType.FORWARD, chat_id=200, message=nested)
    envelope = SimpleNamespace(
        id=10,
        chat_id=9,
        time=1,
        sender=8,
        text="",
        attaches=[],
        link=link,
        status=None,
    )

    class Client:
        contacts: list = []
        chats: list = []
        me = SimpleNamespace(contact=SimpleNamespace(id=1))

        @staticmethod
        async def get_message(chat_id: int, message_id: int):
            del chat_id, message_id
            return None

        async def fetch_history(self, chat_id: int, backward: int = 40, from_time=None):
            del backward, from_time
            envelope.chat_id = chat_id
            return [envelope]

    class Manager:
        def ready_run(self, telegram_id: int):
            del telegram_id
            return SimpleNamespace(
                client=Client(),
                lock=asyncio.Lock(),
                account_id=42,
            )

    service = MiniAppService(None, Manager(), None, None, None)
    body = await service.messages(1, 9, None)
    assert body["messages"][0]["forward"]["attachments"] == []


@pytest.mark.asyncio
async def test_push_message_hydrate_failure_still_publishes() -> None:
    from app.webapp.media import clear_message_fetch_cache

    clear_message_fetch_cache()
    nested = SimpleNamespace(
        id=51,
        chat_id=200,
        text="",
        attaches=[SimpleNamespace(type="PHOTO", base_url="", width=1, height=1)],
        link=None,
    )
    link = SimpleNamespace(type=LinkType.FORWARD, chat_id=200, message=nested)
    message = SimpleNamespace(
        id=10,
        chat_id=9,
        time=1,
        sender=8,
        text="",
        link=link,
        attaches=[],
        status=None,
    )
    published: list[dict] = []

    class Hub:
        async def publish(self, telegram_id: int, payload: dict) -> None:
            del telegram_id
            published.append(payload)

    class Client:
        contacts: list = []
        chats: list = []
        me = SimpleNamespace(contact=SimpleNamespace(id=1))

        async def get_message(self, chat_id: int, message_id: int):
            del chat_id, message_id
            raise RuntimeError("max down")

    service = MiniAppService(None, None, None, Hub(), None)
    run = SimpleNamespace(telegram_id=1, account_id=7, lock=asyncio.Lock())
    pushed = await service._push_message(run, Client(), message, "message")
    assert pushed is True
    assert published and published[0]["type"] == "message"
    assert published[0]["message"]["forward"]["attachments"] == []
