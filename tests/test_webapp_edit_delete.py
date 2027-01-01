"""Правка и удаление своих сообщений из Mini App."""

import asyncio
from types import SimpleNamespace

import pytest

from app.media_cache import MediaCache
from app.models import MessageDirection
from app.webapp.present import present_message
from app.webapp.service import MiniAppService, WebAppError
from tests.test_replies import _bridge, _client, _message, _telegram
from tests.test_sent_sync import _Hub, _Manager, _Run


def _service(client: object, tmp_path, hub: _Hub | None = None, bridge=None):
    run = _Run(client)
    service = MiniAppService(
        None,
        _Manager(run),
        bridge,
        hub,
        MediaCache(str(tmp_path)),
    )
    return service, run


def _own_client(current: object, edited: object | None = None):
    client = _client()
    client.is_connected = True
    calls = {"edit": [], "delete": [], "get": 0}

    async def get_message(chat_id, message_id):
        del chat_id, message_id
        calls["get"] += 1
        return current

    async def edit_message(chat_id, message_id, text=None, attachments=None):
        del attachments
        calls["edit"].append((chat_id, message_id, text))
        return edited if edited is not None else _message(message_id, text or "", sender=7)

    async def delete_message(chat_id, message_ids, for_me):
        calls["delete"].append((chat_id, list(message_ids), for_me))
        return True

    client.get_message = get_message
    client.edit_message = edit_message
    client.delete_message = delete_message
    return client, calls


async def test_mini_app_edit_waits_and_calls_pymax_once(tmp_path) -> None:
    current = _message(41, "было", sender=7)
    edited = _message(41, "стало", sender=7)
    client, calls = _own_client(current, edited)
    hub = _Hub()
    service, _run = _service(client, tmp_path, hub)
    body = await service.edit(5, 100, 41, "стало")
    assert calls["edit"] == [(100, 41, "стало")]
    assert body["text"] == "стало"
    assert body["edited"] is True
    assert hub.events[0][1]["type"] == "edit"
    assert hub.events[0][1]["message"]["text"] == "стало"


async def test_mini_app_edit_does_not_retry_after_disconnect(tmp_path) -> None:
    current = _message(41, "было", sender=7)
    client, calls = _own_client(current)

    async def edit_message(chat_id, message_id, text=None, attachments=None):
        del chat_id, message_id, text, attachments
        calls["edit"].append("drop")
        raise ConnectionError("Not connected to the server")

    client.edit_message = edit_message
    service, _run = _service(client, tmp_path)
    with pytest.raises(WebAppError) as caught:
        await service.edit(5, 100, 41, "стало")
    assert caught.value.detail == "edit_failed"
    assert calls["edit"] == ["drop"]


async def test_mini_app_edit_does_not_call_pymax_without_session(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    current = _message(41, "было", sender=7)
    client, calls = _own_client(current)

    async def never_ready(ready_client, timeout=30.0):
        del ready_client, timeout
        return False

    monkeypatch.setattr(
        "app.webapp.service.wait_max_session_before_send",
        never_ready,
    )
    service, _run = _service(client, tmp_path)
    with pytest.raises(WebAppError) as caught:
        await service.edit(5, 100, 41, "стало")
    assert caught.value.detail == "edit_failed"
    assert calls["edit"] == []


async def test_mini_app_edit_rejects_someone_elses_message(tmp_path) -> None:
    current = _message(41, "чужое", sender=8)
    client, calls = _own_client(current)
    service, _run = _service(client, tmp_path)
    with pytest.raises(WebAppError) as caught:
        await service.edit(5, 100, 41, "стало")
    assert caught.value.status == 403
    assert calls["edit"] == []


async def test_mini_app_edit_updates_the_linked_topic(tmp_path) -> None:
    current = _message(41, "было", sender=7)
    edited = _message(41, "стало", sender=7)
    client, _calls = _own_client(current, edited)
    bridge, links, bot = _bridge()
    links.pairs.append((41, -100, 900, MessageDirection.OUTGOING))
    service, _run = _service(client, tmp_path, bridge=bridge)
    await service.edit(5, 100, 41, "стало")
    assert bot.sent[-1]["edit"] == "стало"
    assert bot.sent[-1]["message_id"] == 900


async def test_mini_app_delete_for_everyone_and_for_me(tmp_path) -> None:
    current = _message(41, "было", sender=7)
    client, calls = _own_client(current)
    hub = _Hub()
    service, _run = _service(client, tmp_path, hub)
    assert await service.delete(5, 100, 41, False) == {"ok": True}
    assert await service.delete(5, 100, 41, True) == {"ok": True}
    assert calls["delete"] == [
        (100, [41], False),
        (100, [41], True),
    ]
    assert hub.events[0][1] == {
        "type": "delete",
        "chatId": "100",
        "messageIds": ["41"],
    }


async def test_mini_app_delete_does_not_retry_after_disconnect(tmp_path) -> None:
    current = _message(41, "было", sender=7)
    client, calls = _own_client(current)

    async def delete_message(chat_id, message_ids, for_me):
        del chat_id, message_ids, for_me
        calls["delete"].append("drop")
        raise ConnectionError("Not connected to the server")

    client.delete_message = delete_message
    service, _run = _service(client, tmp_path)
    with pytest.raises(WebAppError) as caught:
        await service.delete(5, 100, 41, False)
    assert caught.value.detail == "delete_failed"
    assert calls["delete"] == ["drop"]


async def test_mini_app_delete_updates_the_linked_topic(tmp_path) -> None:
    current = _message(41, "было", sender=7)
    client, _calls = _own_client(current)
    bridge, links, bot = _bridge()
    links.pairs.append((41, -100, 900, MessageDirection.OUTGOING))
    service, _run = _service(client, tmp_path, bridge=bridge)
    await service.delete(5, 100, 41, True)
    assert bot.sent[-1] == {"delete": 900, "chat_id": -100}


async def test_live_max_edit_and_delete_still_reach_the_topic(tmp_path) -> None:
    """Входящие правка и удаление из MAX по-прежнему идут в тему и в Mini App."""
    bridge, links, bot = _bridge()
    links.pairs.append((41, -100, 900, MessageDirection.INCOMING))
    client = _client()
    edited = _message(41, "новое", sender=8)
    await bridge.forward_max_edit(1, client, edited)
    await bridge.forward_max_delete(1, 100, [41])
    assert bot.sent[0]["edit"] == "новое"
    assert bot.sent[1]["delete"] == 900
    hub = _Hub()
    service, run = _service(client, tmp_path, hub)
    await service.on_edit(run, client, edited)
    await service.on_delete(
        run,
        SimpleNamespace(chat_id=100, message_ids=[41]),
    )
    assert hub.events[0][1]["type"] == "edit"
    assert hub.events[1][1]["type"] == "delete"


async def test_edit_waits_for_reconnect_then_writes_once(tmp_path) -> None:
    current = _message(41, "было", sender=7)
    edited = _message(41, "стало", sender=7)
    state = {"ready": False}

    class Client:
        me = SimpleNamespace(contact=SimpleNamespace(id=7))
        contacts: list = []
        chats: list = []

        @property
        def _app(self) -> object:
            return SimpleNamespace(
                started=state["ready"],
                connection=SimpleNamespace(is_open=state["ready"]),
            )

        async def get_message(self, chat_id, message_id):
            del chat_id, message_id
            return current

        async def edit_message(self, chat_id, message_id, text=None, attachments=None):
            del chat_id, message_id, text, attachments
            state["calls"] = state.get("calls", 0) + 1
            return edited

    async def heal() -> None:
        await asyncio.sleep(0.05)
        state["ready"] = True

    asyncio.create_task(heal())
    service, _run = _service(Client(), tmp_path)
    body = await service.edit(5, 100, 41, "стало")
    assert body["text"] == "стало"
    assert state["calls"] == 1


def _attached_client(current: object):
    """Клиент, у которого правка сообщения с вложениями не должна вызываться."""
    client, calls = _own_client(current)

    async def edit_message(chat_id, message_id, text=None, attachments=None):
        calls["edit"].append((chat_id, message_id, text, attachments))
        raise AssertionError("правку сообщения с вложениями в MAX не шлём")

    client.edit_message = edit_message
    return client, calls


async def test_mini_app_caption_edit_refuses_photo(tmp_path) -> None:
    current = _message(41, "было", sender=7)
    current.attaches = [SimpleNamespace(type="PHOTO", photo_token="tok-1")]
    client, calls = _attached_client(current)
    service, _run = _service(client, tmp_path)
    with pytest.raises(WebAppError) as caught:
        await service.edit(5, 100, 41, "стало")
    assert caught.value.detail == "edit_not_allowed"
    assert calls["edit"] == []


async def test_mini_app_caption_edit_refuses_sticker(tmp_path) -> None:
    current = _message(41, "было", sender=7)
    current.attaches = [SimpleNamespace(type="STICKER")]
    client, calls = _attached_client(current)
    service, _run = _service(client, tmp_path)
    with pytest.raises(WebAppError) as caught:
        await service.edit(5, 100, 41, "стало")
    assert caught.value.detail == "edit_not_allowed"
    assert calls["edit"] == []


async def test_mini_app_caption_edit_refuses_poll(tmp_path) -> None:
    current = _message(41, "было", sender=7)
    current.attaches = [SimpleNamespace(type="POLL", title="Когда?")]
    client, calls = _attached_client(current)
    service, _run = _service(client, tmp_path)
    with pytest.raises(WebAppError) as caught:
        await service.edit(5, 100, 41, "стало")
    assert caught.value.detail == "edit_not_allowed"
    assert calls["edit"] == []


def test_poll_is_an_attachment_in_the_feed() -> None:
    message = _message(41, "подпись", sender=7)
    message.attaches = [SimpleNamespace(type="POLL", title="Когда?")]
    client = _client()
    body = present_message(message, client, chat=None)
    assert body["text"] == "подпись"
    assert body["attachments"] == [
        {
            "kind": "poll",
            "path": None,
            "name": "Когда?",
            "width": None,
            "height": None,
            "durationMs": None,
            "lottie": False,
        }
    ]


async def test_topic_caption_edit_refuses_photo_once(tmp_path) -> None:
    current = _message(41, "было", sender=7)
    current.attaches = [SimpleNamespace(type="PHOTO", photo_token="tok-1")]
    client, calls = _attached_client(current)
    bridge, links, bot = _bridge()
    links.pairs.append((41, -100, 900, MessageDirection.OUTGOING))
    hub = _Hub()
    _service(client, tmp_path, hub, bridge)
    telegram = _telegram(900, "тт", None)
    await bridge.forward_telegram_edit(client, 1, telegram)
    await bridge.forward_telegram_edit(client, 1, telegram)
    assert calls["edit"] == []
    notices = [
        item
        for item in bot.sent
        if item.get("text") == "Подпись у медиа в MAX изменить нельзя — правка не отправлена."
    ]
    assert len(notices) == 1
    assert notices[0]["chat_id"] == -100
    assert notices[0]["message_thread_id"] == 17
    assert notices[0]["reply_parameters"].message_id == 900


async def test_saved_chat_edit_uses_chat_id_zero(tmp_path) -> None:
    current = _message(41, "Тест", sender=7)
    current.chat_id = 0
    edited = _message(41, "Тест2", sender=7)
    edited.chat_id = 0
    client, calls = _own_client(current, edited)
    service, _run = _service(client, tmp_path)
    body = await service.edit(5, 0, 41, "Тест2")
    assert calls["get"] == 1
    assert calls["edit"] == [(0, 41, "Тест2")]
    assert body["text"] == "Тест2"
    assert body["chatId"] == "0"


async def test_saved_chat_edit_accepts_own_id_as_chat_alias(tmp_path) -> None:
    current = _message(41, "Тест", sender=7)
    current.chat_id = 7
    edited = _message(41, "Тест2", sender=7)
    edited.chat_id = 0
    client, calls = _own_client(current, edited)
    service, _run = _service(client, tmp_path)
    body = await service.edit(5, 0, 41, "Тест2")
    assert calls["edit"] == [(0, 41, "Тест2")]
    assert body["edited"] is True


async def test_saved_chat_edit_falls_back_to_history_when_get_misses(tmp_path) -> None:
    current = _message(41, "Тест", sender=None)
    current.chat_id = 0
    edited = _message(41, "Тест2", sender=7)
    edited.chat_id = None
    client, calls = _own_client(current, edited)

    async def get_message(chat_id, message_id):
        del chat_id, message_id
        calls["get"] += 1
        return None

    async def fetch_history(chat_id, backward=40, from_time=None):
        del backward, from_time
        calls.setdefault("history", []).append(chat_id)
        return [current]

    client.get_message = get_message
    client.fetch_history = fetch_history
    service, _run = _service(client, tmp_path)
    body = await service.edit(5, 0, 41, "Тест2")
    assert calls["history"] == [0]
    assert calls["edit"] == [(0, 41, "Тест2")]
    assert body["chatId"] == "0"
    assert body["text"] == "Тест2"
