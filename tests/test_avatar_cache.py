"""Прокси картинок: файл кэшируется и не качается заново, пока не протух."""

from types import SimpleNamespace

from app.webapp.cache import cached_download, sniff_media_type
from app.webapp.present import present_message


async def test_cached_download_reuses_a_fresh_file(tmp_path) -> None:
    calls = {"n": 0}

    async def fetch(url: str, path, size_limit: int) -> None:
        del url, size_limit
        calls["n"] += 1
        path.write_bytes(b"\xff\xd8\xff\xd9")

    first = await cached_download(tmp_path, "avatar:1", "https://cdn.example/a.jpg", fetch=fetch)
    second = await cached_download(tmp_path, "avatar:1", "https://cdn.example/a.jpg", fetch=fetch)
    assert first == second
    assert first is not None
    assert first.read_bytes().startswith(b"\xff\xd8")
    assert calls["n"] == 1
    assert sniff_media_type(first.read_bytes()) == "image/jpeg"


def test_message_preview_carries_a_photo_and_a_reply() -> None:
    class Photo:
        type = "PHOTO"
        base_url = "https://cdn.example/p.jpg"
        width = 100
        height = 80

    reply = SimpleNamespace(
        type="REPLY",
        chat_name="Анна",
        message=SimpleNamespace(id=4, text="было"),
    )
    message = SimpleNamespace(
        id=9,
        chat_id=3,
        sender=7,
        text="смотри",
        time=1_700_000_000,
        status=None,
        link=reply,
        attaches=[Photo()],
    )
    client = SimpleNamespace(me=SimpleNamespace(contact=SimpleNamespace(id=7)), contacts=[])
    body = present_message(message, client, chat=None)
    assert body["own"] is True
    assert body["text"] == "смотри"
    assert body["attachments"][0]["kind"] == "photo"
    assert body["attachments"][0]["path"] == "/api/media/3/9/0"
    assert body["reply"]["text"] == "было"
    assert body["reply"]["senderName"] == "Анна"
