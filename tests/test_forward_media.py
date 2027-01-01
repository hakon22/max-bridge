"""Прокси медиа во вложенных пересылках."""

from types import SimpleNamespace

import pytest
from pymax.types.domain.enums import LinkType

from app.webapp.media import attachment_source_forward, hydrate_forward_attachments
from app.webapp.present import forward_media_owner, forward_message_fetch_candidates


def _forward_link(
    *,
    chat_id: int | None,
    nested: SimpleNamespace,
) -> SimpleNamespace:
    return SimpleNamespace(
        type=LinkType.FORWARD,
        chat_id=chat_id,
        chat_name=None,
        message=nested,
    )


def test_forward_media_owner_prefers_nested_source() -> None:
    nested = SimpleNamespace(id=51, chat_id=200, attaches=[])
    link = _forward_link(chat_id=200, nested=nested)
    envelope = SimpleNamespace(id=10, chat_id=3, link=link, attaches=[])
    assert forward_media_owner(envelope, 0) == (200, 51)


def test_fetch_candidates_negative_channel_source() -> None:
    nested = SimpleNamespace(id=51, chat_id=None, attaches=[])
    link = _forward_link(chat_id=-69110159553957, nested=nested)
    envelope = SimpleNamespace(id=10, chat_id=3, link=link, attaches=[])
    assert forward_message_fetch_candidates(envelope, 0) == [
        (-69110159553957, 51),
        (3, 10),
    ]


def test_forward_media_owner_hidden_chat_zero_uses_envelope() -> None:
    nested = SimpleNamespace(id=51, chat_id=0, attaches=[])
    link = _forward_link(chat_id=0, nested=nested)
    envelope = SimpleNamespace(id=10, chat_id=3, link=link, attaches=[])
    assert forward_media_owner(envelope, 0) == (3, 10)


@pytest.mark.asyncio
async def test_forward_video_uses_source_message_for_video_play() -> None:
    nested = SimpleNamespace(
        id=51,
        chat_id=200,
        text="",
        attaches=[
            SimpleNamespace(
                type="VIDEO",
                video_id=901,
                thumbnail="https://cdn.example/thumb.jpg",
            )
        ],
        link=None,
    )
    link = _forward_link(chat_id=200, nested=nested)
    envelope = SimpleNamespace(id=10, chat_id=3, link=link, attaches=[])
    calls: list[tuple[int, int, int]] = []

    async def get_video_by_id(chat_id: int, message_id: int, video_id: int):
        calls.append((chat_id, message_id, video_id))
        return SimpleNamespace(url="https://cdn.example/video.mp4")

    client = SimpleNamespace(get_video_by_id=get_video_by_id)
    url = await attachment_source_forward(client, envelope, 0, 0, "file")
    assert url == "https://cdn.example/video.mp4"
    assert calls == [(200, 51, 901)]


@pytest.mark.asyncio
async def test_forward_channel_video_falls_back_to_envelope() -> None:
    nested = SimpleNamespace(
        id=51,
        chat_id=300,
        text="",
        attaches=[
            SimpleNamespace(
                type="VIDEO",
                video_id=901,
                thumbnail="https://cdn.example/thumb.jpg",
            )
        ],
        link=None,
    )
    link = _forward_link(chat_id=300, nested=nested)
    envelope = SimpleNamespace(id=10, chat_id=3, link=link, attaches=[])
    calls: list[tuple[int, int, int]] = []

    async def get_video_by_id(chat_id: int, message_id: int, video_id: int):
        calls.append((chat_id, message_id, video_id))
        if chat_id == 300:
            return None
        return SimpleNamespace(url="https://cdn.example/channel.mp4")

    client = SimpleNamespace(get_video_by_id=get_video_by_id)
    url = await attachment_source_forward(client, envelope, 0, 0, "file")
    assert url == "https://cdn.example/channel.mp4"
    assert calls == [(300, 51, 901), (3, 10, 901)]


@pytest.mark.asyncio
async def test_hydrate_forward_sets_base_url_for_proxy() -> None:
    from app.webapp.media import clear_message_fetch_cache

    clear_message_fetch_cache()
    stale = SimpleNamespace(
        id=52,
        chat_id=201,
        text="",
        attaches=[
            SimpleNamespace(
                type="PHOTO",
                base_url="",
                photo_id=77,
                photo_token="tok",
                width=10,
                height=10,
            )
        ],
        link=None,
    )
    fresh_photo = SimpleNamespace(
        type="PHOTO",
        base_url="https://cdn.example/photo.jpg",
        width=10,
        height=10,
    )
    link = _forward_link(chat_id=201, nested=stale)
    envelope = SimpleNamespace(id=11, chat_id=3, link=link, attaches=[])
    requests: list[tuple[int, int]] = []

    async def get_message(chat_id: int, message_id: int):
        requests.append((chat_id, message_id))
        return SimpleNamespace(id=message_id, chat_id=chat_id, attaches=[fresh_photo], link=None)

    client = SimpleNamespace(get_message=get_message)
    await hydrate_forward_attachments(client, envelope)
    url = await attachment_source_forward(client, envelope, 0, 0, "file")
    assert url == "https://cdn.example/photo.jpg"
    assert requests[0] == (201, 52)
