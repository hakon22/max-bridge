"""Полная пересылка в JSON Mini App."""

from types import SimpleNamespace

import pytest
from pymax.types.domain.enums import LinkType

from app.webapp.media import attachment_source_forward
from app.webapp.present import forward_nested_message, message_preview, present_message


def _client() -> SimpleNamespace:
    return SimpleNamespace(
        me=SimpleNamespace(contact=SimpleNamespace(id=7, names=[])),
        contacts=[
            SimpleNamespace(
                id=8,
                first_name="Аня",
                last_name=None,
                names=[SimpleNamespace(name="Аня", first_name=None, last_name=None)],
            ),
        ],
        chats=[],
    )


class _Photo:
    type = "PHOTO"
    base_url = "https://cdn.example/photo.jpg"
    width = 400
    height = 300


class _Video:
    type = "VIDEO"
    video_id = 901
    thumbnail = "https://cdn.example/thumb.jpg"
    width = 640
    height = 360
    duration = 12


def _forward_link(
    *,
    chat_id: int | None,
    chat_name: str | None,
    nested: SimpleNamespace,
    chat_icon_url: str | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        type=LinkType.FORWARD,
        chat_id=chat_id,
        chat_name=chat_name,
        chat_icon_url=chat_icon_url,
        message=nested,
    )


def test_message_preview_forward_photo() -> None:
    nested = SimpleNamespace(
        id=50,
        chat_id=100,
        sender=8,
        text="",
        attaches=[SimpleNamespace(type="PHOTO")],
        link=None,
    )
    link = _forward_link(chat_id=100, chat_name="Татьяна", nested=nested)
    message = SimpleNamespace(
        id=9,
        chat_id=3,
        sender=8,
        text="",
        link=link,
        attaches=[],
    )
    assert message_preview(message, own=False) == "Переслано: Фото"


def test_forward_text_only() -> None:
    nested = SimpleNamespace(
        id=50,
        chat_id=100,
        sender=8,
        text="длинный текст пересылки",
        attaches=[],
        link=None,
    )
    link = _forward_link(chat_id=100, chat_name="Канал новостей", nested=nested)
    message = SimpleNamespace(
        id=9,
        chat_id=3,
        sender=7,
        text="",
        time=1,
        status=None,
        link=link,
        attaches=[],
    )
    body = present_message(message, _client(), chat=None)
    assert body["reply"] is None
    forward = body["forward"]
    assert forward["sourceName"] == "Канал новостей"
    assert forward["sourceAvatarKind"] == "CHAT"
    assert forward["sourceAvatarId"] == "100"
    assert forward["text"] == "длинный текст пересылки"
    assert forward["attachments"] == []
    assert forward["nested"] is None


def _forward_photo_message(*, base_url: str) -> SimpleNamespace:
    nested = SimpleNamespace(
        id=51,
        chat_id=200,
        sender=8,
        text="",
        attaches=[
            SimpleNamespace(
                type="PHOTO",
                base_url=base_url,
                photo_id=5,
                photo_token="t",
                width=10,
                height=10,
            )
        ],
        link=None,
    )
    link = _forward_link(chat_id=200, chat_name="Татьяна", nested=nested)
    return SimpleNamespace(
        id=10,
        chat_id=3,
        sender=7,
        text="",
        time=1,
        status=None,
        link=link,
        attaches=[],
    )


def test_forward_photo_without_base_url_shows_unavailable_after_present_only() -> None:
    body = present_message(_forward_photo_message(base_url=""), _client(), chat=None)
    assert body["forward"]["attachments"] == []
    assert "Фото недоступно" in body["forward"]["text"]


@pytest.mark.asyncio
async def test_forward_photo_hydrated_before_present_gets_media_path() -> None:
    from app.webapp.media import clear_message_fetch_cache, hydrate_forward_attachments

    clear_message_fetch_cache()
    message = _forward_photo_message(base_url="")

    async def get_message(chat_id: int, message_id: int):
        assert chat_id == 200 and message_id == 51
        return SimpleNamespace(
            id=51,
            chat_id=200,
            attaches=[
                SimpleNamespace(
                    type="PHOTO",
                    base_url="https://cdn.example/fixed.jpg",
                    width=10,
                    height=10,
                )
            ],
            link=None,
        )

    await hydrate_forward_attachments(
        SimpleNamespace(get_message=get_message),
        message,
        cache_scope="t-present",
    )
    body = present_message(message, _client(), chat=None)
    assert body["forward"]["attachments"][0]["kind"] == "photo"
    assert body["forward"]["attachments"][0]["path"] == "/api/media/3/10/0?forward=0"
    assert "Фото недоступно" not in body["forward"]["text"]


def test_forward_photo_uses_envelope_media_path() -> None:
    nested = SimpleNamespace(
        id=51,
        chat_id=200,
        sender=8,
        text="",
        attaches=[_Photo()],
        link=None,
    )
    link = _forward_link(chat_id=0, chat_name=None, nested=nested)
    message = SimpleNamespace(
        id=10,
        chat_id=3,
        sender=7,
        text="",
        time=2,
        status=None,
        link=link,
        attaches=[],
    )
    body = present_message(message, _client(), chat=None)
    attach = body["forward"]["attachments"][0]
    assert attach["kind"] == "photo"
    assert attach["path"] == "/api/media/3/10/0?forward=0"
    assert body["forward"]["sourceName"] == "Аня"
    assert body["forward"]["sourceAvatarKind"] == "USER"
    assert body["forward"]["sourceAvatarId"] == "8"


async def test_forward_attachment_source_reads_nested_photo() -> None:
    nested = SimpleNamespace(
        id=51,
        chat_id=0,
        sender=8,
        text="",
        attaches=[_Photo()],
        link=None,
    )
    link = _forward_link(chat_id=0, chat_name=None, nested=nested)
    envelope = SimpleNamespace(id=10, chat_id=3, link=link, attaches=[])
    assert forward_nested_message(envelope, 0) is nested
    url = await attachment_source_forward(object(), envelope, 0, 0, "file")
    assert url == "https://cdn.example/photo.jpg"


def test_forward_photo_and_comment() -> None:
    nested = SimpleNamespace(
        id=51,
        chat_id=200,
        sender=8,
        text="",
        attaches=[_Photo()],
        link=None,
    )
    link = _forward_link(chat_id=200, chat_name="Татьяна", nested=nested)
    message = SimpleNamespace(
        id=10,
        chat_id=3,
        sender=7,
        text="смотри фото",
        time=2,
        status=None,
        link=link,
        attaches=[],
    )
    body = present_message(message, _client(), chat=None)
    assert body["text"] == "смотри фото"
    assert body["attachments"] == []
    attach = body["forward"]["attachments"][0]
    assert attach["kind"] == "photo"
    assert attach["path"] == "/api/media/3/10/0?forward=0"


def test_forward_video_channel_avatar() -> None:
    nested = SimpleNamespace(
        id=52,
        chat_id=201,
        sender=1,
        text="",
        attaches=[_Video()],
        link=None,
    )
    link = _forward_link(
        chat_id=201,
        chat_name="Ролики",
        nested=nested,
        chat_icon_url="https://cdn.example/icon.png",
    )
    message = SimpleNamespace(
        id=11,
        chat_id=3,
        sender=7,
        text="",
        time=3,
        status=None,
        link=link,
        attaches=[],
    )
    body = present_message(message, _client(), chat=None)
    forward = body["forward"]
    attach = forward["attachments"][0]
    assert attach["kind"] == "video"
    assert attach["poster"] is True
    assert attach["path"] == "/api/media/3/11/0?forward=0"
    assert forward["sourceAvatarKind"] == "CHAT"
    assert forward["sourceHasAvatar"] is True


def test_forward_multiple_attachments() -> None:
    nested = SimpleNamespace(
        id=53,
        chat_id=202,
        sender=8,
        text="два файла",
        attaches=[_Photo(), _Video()],
        link=None,
    )
    link = _forward_link(chat_id=202, chat_name="Альбом", nested=nested)
    message = SimpleNamespace(
        id=12,
        chat_id=3,
        sender=7,
        text="",
        time=4,
        status=None,
        link=link,
        attaches=[],
    )
    body = present_message(message, _client(), chat=None)
    assert body["forward"]["text"] == "два файла"
    assert len(body["forward"]["attachments"]) == 2
    assert body["forward"]["attachments"][1]["path"] == "/api/media/3/12/1?forward=0"


def test_forward_long_text_not_truncated() -> None:
    long_text = "абвгд " * 120
    nested = SimpleNamespace(
        id=54,
        chat_id=203,
        sender=8,
        text=long_text,
        attaches=[],
        link=None,
    )
    link = _forward_link(chat_id=203, chat_name="Чат", nested=nested)
    message = SimpleNamespace(
        id=13,
        chat_id=3,
        sender=7,
        text="",
        time=5,
        status=None,
        link=link,
        attaches=[],
    )
    body = present_message(message, _client(), chat=None)
    assert body["forward"]["text"] == long_text.strip()


def test_nested_forward() -> None:
    inner_nested = SimpleNamespace(
        id=60,
        chat_id=300,
        sender=1,
        text="внутренний",
        attaches=[],
        link=None,
    )
    inner_link = _forward_link(chat_id=300, chat_name="Макс", nested=inner_nested)
    outer_nested = SimpleNamespace(
        id=55,
        chat_id=204,
        sender=8,
        text="обёртка",
        attaches=[],
        link=inner_link,
    )
    link = _forward_link(chat_id=204, chat_name="Внешний", nested=outer_nested)
    message = SimpleNamespace(
        id=14,
        chat_id=3,
        sender=7,
        text="",
        time=6,
        status=None,
        link=link,
        attaches=[],
    )
    body = present_message(message, _client(), chat=None)
    assert body["reply"] is None
    assert body["forward"]["sourceName"] == "Внешний"
    inner = body["forward"]["nested"]
    assert inner is not None
    assert inner["sourceName"] == "Макс"
    assert inner["text"] == "внутренний"


def test_unknown_forward_sender_name_is_null() -> None:
    nested = SimpleNamespace(
        id=56,
        chat_id=0,
        sender=999,
        text="текст",
        attaches=[],
        link=None,
    )
    link = _forward_link(chat_id=0, chat_name=None, nested=nested)
    message = SimpleNamespace(
        id=16,
        chat_id=3,
        sender=7,
        text="",
        time=8,
        status=None,
        link=link,
        attaches=[],
    )
    body = present_message(message, _client(), chat=None)
    assert body["forward"]["sourceName"] is None
    assert body["forward"]["sourceAvatarKind"] == "USER"
    assert body["forward"]["sourceAvatarId"] == "999"


def test_reply_still_short_and_forward_absent() -> None:
    reply = SimpleNamespace(
        type=LinkType.REPLY,
        chat_name=None,
        chat_id=3,
        message=SimpleNamespace(id=4, text="было давно", sender=8, attaches=[]),
    )
    message = SimpleNamespace(
        id=15,
        chat_id=3,
        sender=7,
        text="ответ",
        time=7,
        status=None,
        link=reply,
        attaches=[],
    )
    body = present_message(message, _client(), chat=None)
    assert body["forward"] is None
    assert body["reply"]["text"] == "было давно"
    assert len(body["reply"]["text"]) <= 200
