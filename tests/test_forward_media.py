"""Прокси медиа во вложенных пересылках."""

from types import SimpleNamespace

import pytest
from pymax.types.domain.enums import LinkType

from app.webapp.media import attachment_source_forward
from app.webapp.present import forward_media_owner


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
async def test_forward_photo_without_base_url_uses_file_by_id() -> None:
    nested = SimpleNamespace(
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
    link = _forward_link(chat_id=201, nested=nested)
    envelope = SimpleNamespace(id=11, chat_id=3, link=link, attaches=[])
    calls: list[tuple[int, int, int]] = []

    async def get_file_by_id(chat_id: int, message_id: int, file_id: int):
        calls.append((chat_id, message_id, file_id))
        return SimpleNamespace(url="https://cdn.example/photo.jpg")

    client = SimpleNamespace(get_file_by_id=get_file_by_id)
    url = await attachment_source_forward(client, envelope, 0, 0, "file")
    assert url == "https://cdn.example/photo.jpg"
    assert calls == [(201, 52, 77)]