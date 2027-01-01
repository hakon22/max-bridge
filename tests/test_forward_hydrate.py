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
    hydrate_forward_attachments_many,
)
from app.webapp.present import forward_message_fetch_candidates, present_message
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


def test_fetch_candidates_source_without_envelope() -> None:
    nested = SimpleNamespace(id=51, chat_id=200, attaches=[])
    link = SimpleNamespace(type=LinkType.FORWARD, chat_id=200, message=nested)
    envelope = SimpleNamespace(id=10, chat_id=3, link=link, attaches=[])
    assert forward_message_fetch_candidates(envelope, 0, include_envelope=False) == [(200, 51)]
    assert forward_message_fetch_candidates(envelope, 0) == [(200, 51), (3, 10)]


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


def _envelope_clobber_client_factory(
    fetched_pairs: list[tuple[int, int]],
) -> type:
    outer_shell = SimpleNamespace(id=51, chat_id=200, text="", attaches=[], link=None)
    inner_photo_shell = SimpleNamespace(type="PHOTO", base_url="", width=1, height=1)
    inner_nested_shell = SimpleNamespace(
        id=77,
        chat_id=300,
        text="",
        attaches=[inner_photo_shell],
        link=None,
    )
    inner_link = SimpleNamespace(
        type=LinkType.FORWARD,
        chat_id=300,
        message=inner_nested_shell,
    )
    outer_fetched = SimpleNamespace(
        id=51,
        chat_id=200,
        text="",
        attaches=[],
        link=inner_link,
    )
    history_outer_shell = SimpleNamespace(id=51, chat_id=200, text="", attaches=[], link=None)
    envelope_bad = SimpleNamespace(
        id=10,
        chat_id=9,
        text="",
        attaches=[],
        link=SimpleNamespace(type=LinkType.FORWARD, chat_id=200, message=history_outer_shell),
    )
    inner_resolved = SimpleNamespace(
        id=77,
        chat_id=300,
        text="",
        attaches=[
            SimpleNamespace(
                type="PHOTO",
                base_url="https://cdn.example/inner.jpg",
                width=1,
                height=1,
            )
        ],
        link=None,
    )
    link = SimpleNamespace(type=LinkType.FORWARD, chat_id=200, message=outer_shell)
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
        async def get_messages(chat_id: int, message_ids: list[int]):
            batch = []
            for message_id in message_ids:
                pair = (chat_id, message_id)
                fetched_pairs.append(pair)
                if pair == (200, 51):
                    batch.append(outer_fetched)
                elif pair == (9, 10):
                    batch.append(envelope_bad)
                elif pair == (300, 77):
                    batch.append(inner_resolved)
            return batch

        @staticmethod
        async def get_message(chat_id: int, message_id: int):
            rows = await Client.get_messages(chat_id, [message_id])
            return rows[0] if rows else None

    return Client, envelope


@pytest.mark.asyncio
async def test_envelope_fallback_does_not_clobber_source_nested_forward_history() -> None:
    clear_message_fetch_cache()
    fetched_pairs: list[tuple[int, int]] = []
    client_cls, envelope = _envelope_clobber_client_factory(fetched_pairs)

    class HistoryClient(client_cls):
        async def fetch_history(self, chat_id: int, backward: int = 40, from_time=None):
            del backward, from_time
            envelope.chat_id = chat_id
            return [envelope]

    class Manager:
        def ready_run(self, telegram_id: int):
            del telegram_id
            return SimpleNamespace(
                client=HistoryClient(),
                lock=asyncio.Lock(),
                account_id=42,
            )

    service = MiniAppService(None, Manager(), None, None, None)
    body = await service.messages(1, 9, None)
    assert (200, 51) in fetched_pairs
    assert (300, 77) in fetched_pairs
    assert body["messages"][0]["forward"]["nested"] is not None
    nested = body["messages"][0]["forward"]["nested"]
    paths = [item.get("path") for item in nested.get("attachments", [])]
    assert any(path and "/api/media" in path for path in paths)


@pytest.mark.asyncio
async def test_envelope_fallback_does_not_clobber_source_nested_forward_live() -> None:
    clear_message_fetch_cache()
    fetched_pairs: list[tuple[int, int]] = []
    client_cls, envelope = _envelope_clobber_client_factory(fetched_pairs)

    await hydrate_forward_attachments_many(
        client_cls(),
        [envelope],
        cache_scope="t-envelope-clobber",
    )
    assert (200, 51) in fetched_pairs
    assert (300, 77) in fetched_pairs
    body = present_message(envelope, client_cls(), None)
    assert body["forward"]["nested"] is not None
    paths = [item.get("path") for item in body["forward"]["nested"].get("attachments", [])]
    assert any(path and "/api/media" in path for path in paths)


@pytest.mark.asyncio
async def test_nested_forward_hydrates_after_outer_msg_get() -> None:
    """Внутренний FORWARD с фото появляется только после MSG_GET внешней оболочки."""
    clear_message_fetch_cache()
    outer_shell = SimpleNamespace(id=51, chat_id=200, text="", attaches=[], link=None)
    inner_photo_shell = SimpleNamespace(type="PHOTO", base_url="", width=1, height=1)
    inner_nested_shell = SimpleNamespace(
        id=77,
        chat_id=300,
        text="",
        attaches=[inner_photo_shell],
        link=None,
    )
    inner_link = SimpleNamespace(
        type=LinkType.FORWARD,
        chat_id=300,
        message=inner_nested_shell,
    )
    outer_fetched = SimpleNamespace(
        id=51,
        chat_id=200,
        text="",
        attaches=[],
        link=inner_link,
    )
    inner_resolved = SimpleNamespace(
        id=77,
        chat_id=300,
        text="",
        attaches=[
            SimpleNamespace(
                type="PHOTO",
                base_url="https://cdn.example/inner.jpg",
                width=1,
                height=1,
            )
        ],
        link=None,
    )
    link = SimpleNamespace(type=LinkType.FORWARD, chat_id=200, message=outer_shell)
    envelope = SimpleNamespace(
        id=10,
        chat_id=3,
        time=1,
        sender=8,
        text="",
        attaches=[],
        link=link,
        status=None,
    )
    fetched_pairs: list[tuple[int, int]] = []

    class Client:
        contacts: list = []
        chats: list = []
        me = SimpleNamespace(contact=SimpleNamespace(id=1))

        @staticmethod
        async def get_messages(chat_id: int, message_ids: list[int]):
            batch = []
            for message_id in message_ids:
                pair = (chat_id, message_id)
                fetched_pairs.append(pair)
                if pair == (200, 51):
                    batch.append(outer_fetched)
                elif pair == (300, 77):
                    batch.append(inner_resolved)
            return batch

        @staticmethod
        async def get_message(chat_id: int, message_id: int):
            pairs = await Client.get_messages(chat_id, [message_id])
            return pairs[0] if pairs else None

    await hydrate_forward_attachments_many(
        Client(),
        [envelope],
        cache_scope="t-nested-depth",
    )
    assert (200, 51) in fetched_pairs
    assert (300, 77) in fetched_pairs
    body = present_message(envelope, Client(), None)
    inner_block = body["forward"]["nested"]
    paths = [item.get("path") for item in inner_block.get("attachments", [])]
    assert any(path and "/api/media" in path for path in paths)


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
