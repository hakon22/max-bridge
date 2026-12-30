"""Полная пересылка в JSON Mini App."""

from types import SimpleNamespace

from pymax.types.domain.enums import LinkType

from app.webapp.present import present_message


def _client() -> SimpleNamespace:
    return SimpleNamespace(
        me=SimpleNamespace(contact=SimpleNamespace(id=7, names=[])),
        contacts=[SimpleNamespace(id=8, first_name="Аня", last_name=None, names=[])],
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
    chat_id: int,
    chat_name: str | None,
    nested: SimpleNamespace,
) -> SimpleNamespace:
    return SimpleNamespace(
        type=LinkType.FORWARD,
        chat_id=chat_id,
        chat_name=chat_name,
        message=nested,
    )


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
    assert body["forward"]["sourceName"] == "Канал новостей"
    assert body["forward"]["text"] == "длинный текст пересылки"
    assert body["forward"]["attachments"] == []
    assert body["forward"]["nested"] is None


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
    assert attach["path"] == "/api/media/200/51/0"


def test_forward_video() -> None:
    nested = SimpleNamespace(
        id=52,
        chat_id=201,
        sender=1,
        text="",
        attaches=[_Video()],
        link=None,
    )
    link = _forward_link(chat_id=201, chat_name=None, nested=nested)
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
    attach = body["forward"]["attachments"][0]
    assert attach["kind"] == "video"
    assert attach["poster"] is True
    assert attach["path"] == "/api/media/201/52/0"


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
    assert body["forward"]["attachments"][0]["kind"] == "photo"
    assert body["forward"]["attachments"][1]["kind"] == "video"
    assert body["forward"]["attachments"][1]["path"] == "/api/media/202/53/1"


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
    assert body["forward"]["text"] == "обёртка"
    inner = body["forward"]["nested"]
    assert inner is not None
    assert inner["sourceName"] == "Макс"
    assert inner["text"] == "внутренний"
    assert inner["nested"] is None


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
