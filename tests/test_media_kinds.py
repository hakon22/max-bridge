"""Служебные вложения не становятся файлами, стикер без time читается, видео берёт MP4."""

import asyncio
import gzip
from types import SimpleNamespace

from pymax.types.domain.message import Message

from app.delivery.bridge import Bridge
from app.titles import MAX_SERVICE_TITLE
from app.webapp import media as media_module
from app.webapp.cache import cached_download
from app.webapp.media import attachment_source, best_video_url
from app.webapp.present import attachment_kind, present_message
from app.webapp.pymax_compat import relax_incoming_models
from tests.test_forum_topics import _bad, _Bot, _Row


def test_control_and_keyboard_are_not_files() -> None:
    control = SimpleNamespace(type="CONTROL", event="new_login", title="Новый вход")
    keyboard = SimpleNamespace(
        type="INLINE_KEYBOARD",
        keyboard=SimpleNamespace(
            buttons=[[SimpleNamespace(text="Открыть", url="https://max.ru/app")]],
        ),
    )
    assert attachment_kind(control) == "control"
    assert attachment_kind(keyboard) == "keyboard"
    message = SimpleNamespace(
        id=1,
        chat_id=2,
        sender=3,
        text="welcome.saved.dialog.message",
        time=1,
        status=None,
        link=None,
        attaches=[control, keyboard],
    )
    client = SimpleNamespace(me=SimpleNamespace(contact=SimpleNamespace(id=9)), contacts=[])
    body = present_message(message, client, chat=None)
    assert body["attachments"] == []
    assert body["text"] == "Сохраняйте сюда сообщения, файлы и заметки."
    assert body["keyboard"] == [[{"text": "Открыть", "url": "https://max.ru/app"}]]


def test_audio_and_a_saved_voice_file_are_voice_bubbles() -> None:
    audio = SimpleNamespace(type="AUDIO", url="https://cdn.example/a.ogg", wave=None, audio_id=None)
    saved = SimpleNamespace(type="FILE", name="voice.webm", file_id=4, url=None)
    notes = SimpleNamespace(type="FILE", name="заметка.txt", file_id=5)
    assert attachment_kind(audio) == "voice"
    assert attachment_kind(saved) == "voice"
    assert attachment_kind(notes) == "file"


def test_unknown_i18n_key_is_hidden() -> None:
    message = SimpleNamespace(
        id=1,
        chat_id=2,
        sender=3,
        text="some.other.dialog.key",
        time=1,
        status=None,
        link=None,
        attaches=[],
    )
    client = SimpleNamespace(me=None, contacts=[])
    body = present_message(message, client, chat=None)
    assert body["text"] == ""


def test_sticker_without_time_still_parses() -> None:
    relax_incoming_models()
    message = Message.model_validate(
        {
            "id": 11,
            "chatId": 22,
            "sender": 33,
            "time": 1_700_000_000_000,
            "type": "USER",
            "attaches": [
                {
                    "_type": "STICKER",
                    "stickerId": 5,
                    "url": "https://cdn.example/s.webp",
                    "lottieUrl": "https://cdn.example/s.tgs",
                    "width": 128,
                    "height": 128,
                    "stickerType": "STATIC",
                    "audio": False,
                    "authorType": "USER",
                }
            ],
        }
    )
    assert message.attaches[0].time == 0
    body = present_message(message, SimpleNamespace(me=None, contacts=[]), chat=None)
    assert body["attachments"][0]["kind"] == "sticker"
    assert body["attachments"][0]["lottie"] is False


def test_animated_sticker_keeps_lottie_and_a_raster_url_does_not() -> None:
    relax_incoming_models()
    animated = Message.model_validate(
        {
            "id": 12,
            "chatId": 22,
            "sender": 33,
            "time": 1_700_000_000_000,
            "type": "USER",
            "attaches": [
                {
                    "_type": "STICKER",
                    "stickerId": 6,
                    "url": "https://cdn.example/a.webp",
                    "lottieUrl": "https://cdn.example/a.tgs",
                    "width": 128,
                    "height": 128,
                    "stickerType": "LOTTIE",
                    "audio": False,
                    "authorType": "USER",
                }
            ],
        }
    )
    raster = Message.model_validate(
        {
            "id": 13,
            "chatId": 22,
            "sender": 33,
            "time": 1_700_000_000_000,
            "type": "USER",
            "attaches": [
                {
                    "_type": "STICKER",
                    "stickerId": 7,
                    "url": "https://cdn.example/b.webp",
                    "lottieUrl": "https://cdn.example/b.webp",
                    "width": 128,
                    "height": 128,
                    "stickerType": "LOTTIE",
                    "audio": False,
                    "authorType": "USER",
                }
            ],
        }
    )
    client = SimpleNamespace(me=None, contacts=[])
    assert present_message(animated, client, chat=None)["attachments"][0]["lottie"] is True
    assert present_message(raster, client, chat=None)["attachments"][0]["lottie"] is False


async def test_video_url_is_asked_once_within_the_ttl() -> None:
    media_module._resolved_urls.clear()
    media_module._inflight.clear()
    calls: list[tuple[int, int, int]] = []

    async def get_video_by_id(chat_id: int, message_id: int, video_id: int):
        calls.append((chat_id, message_id, video_id))
        await asyncio.sleep(0.01)
        return SimpleNamespace(url="https://cdn.example/v.mp4")

    client = SimpleNamespace(get_video_by_id=get_video_by_id)
    message = SimpleNamespace(
        chat_id=1,
        id=2,
        attaches=[SimpleNamespace(type="VIDEO", video_id=3, thumbnail=None)],
    )
    first, second = await asyncio.gather(
        attachment_source(client, message, 0, "file"),
        attachment_source(client, message, 0, "file"),
    )
    third = await attachment_source(client, message, 0, "file")
    assert first == second == third == "https://cdn.example/v.mp4"
    assert calls == [(1, 2, 3)]


async def test_missing_file_is_not_asked_again_within_the_miss_ttl() -> None:
    media_module._resolved_urls.clear()
    media_module._inflight.clear()
    calls: list[int] = []

    async def get_file_by_id(chat_id: int, message_id: int, file_id: int):
        del chat_id, message_id, file_id
        calls.append(1)
        return None

    client = SimpleNamespace(get_file_by_id=get_file_by_id)
    message = SimpleNamespace(
        chat_id=672229340,
        id=117728851642120423,
        attaches=[SimpleNamespace(type="FILE", file_id=9, video_id=None, audio_id=None)],
    )
    assert await attachment_source(client, message, 0, "file") is None
    assert await attachment_source(client, message, 0, "file") is None
    assert calls == [1]


async def test_file_miss_falls_back_to_video_id() -> None:
    media_module._resolved_urls.clear()
    media_module._inflight.clear()
    seen: list[str] = []

    async def get_file_by_id(chat_id: int, message_id: int, file_id: int):
        del chat_id, message_id, file_id
        seen.append("file")
        return None

    async def get_video_by_id(chat_id: int, message_id: int, video_id: int):
        del chat_id, message_id
        seen.append(f"video:{video_id}")
        return SimpleNamespace(url="https://cdn.example/v.mp4")

    client = SimpleNamespace(get_file_by_id=get_file_by_id, get_video_by_id=get_video_by_id)
    message = SimpleNamespace(
        chat_id=1,
        id=2,
        attaches=[SimpleNamespace(type="FILE", file_id=9, video_id=4, audio_id=None)],
    )
    assert await attachment_source(client, message, 0, "file") == "https://cdn.example/v.mp4"
    assert seen == ["file", "video:4"]


def test_best_video_url_ignores_a_null_url() -> None:
    info = SimpleNamespace(
        url=None,
        model_dump=lambda: {"url": None, "MP4_360": "https://cdn.example/360.mp4"},
        model_extra={"MP4_720": "https://cdn.example/720.mp4", "url": None},
    )
    assert best_video_url(info) == "https://cdn.example/720.mp4"


async def test_failed_download_does_not_leave_a_file(tmp_path) -> None:
    async def fetch(url: str, path, size_limit: int) -> None:
        del url, size_limit
        path.write_bytes(b"half")
        raise OSError("оборвалось")

    result = await cached_download(tmp_path, "media:1", "https://cdn.example/v.mp4", fetch=fetch)
    assert result is None
    assert not any(path.is_file() for path in tmp_path.rglob("*"))


async def test_lottie_gzip_is_unwrapped(tmp_path) -> None:
    packed = gzip.compress(b'{"v":"5.5.7"}')

    async def fetch(url: str, path, size_limit: int) -> None:
        del url, size_limit
        path.write_bytes(packed)

    result = await cached_download(
        tmp_path,
        "sticker",
        "https://cdn.example/s.tgs",
        fetch=fetch,
        lottie=True,
    )
    assert result is not None
    assert result.read_bytes() == b'{"v":"5.5.7"}'
    assert not result.name.endswith(".part")


async def test_same_topic_name_is_not_sent_twice() -> None:
    bot = _Bot()
    bridge = Bridge(_Repo(), bot, None, None)
    row = _Row(17)
    assert await bridge._reuse_topic(-100, row, MAX_SERVICE_TITLE) is True
    assert await bridge._reuse_topic(-100, row, MAX_SERVICE_TITLE) is True
    assert bot.edits == [(-100, 17, MAX_SERVICE_TITLE)]


async def test_topic_not_modified_is_success_and_not_repeated() -> None:
    bot = _Bot(edit_error=_bad("TOPIC_NOT_MODIFIED"))
    bridge = Bridge(_Repo(), bot, None, None)
    row = _Row(17)
    assert await bridge._reuse_topic(-100, row, MAX_SERVICE_TITLE) is True
    bot.edit_error = None
    assert await bridge._reuse_topic(-100, row, MAX_SERVICE_TITLE) is True
    assert bot.edits == []
    assert row.telegram_topic_id == 17


class _Repo:
    async def set_topic(self, chat_row_id: int, topic_id: int) -> None:
        del chat_row_id, topic_id
