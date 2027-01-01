"""Свои отправки попадают и в список, и в ленту Mini App.

Opcode 128 не возвращается сессии, которая отправила сообщение. Ответ opcode 64
сам кладётся в журнал и в сокет. История MAX, где этого сообщения ещё нет,
дополняется из журнала без второй копии.
"""

import asyncio
import logging

import pytest

from app.media_cache import MediaCache
from app.models import MessageDirection
from app.webapp.present import present_chat
from app.webapp.service import MiniAppService
from tests.test_replies import _bridge, _client, _message, _telegram

_MOMENT = 1_735_000_000_000


class _Hub:
    """Сокет Mini App в памяти."""

    def __init__(self) -> None:
        self.events: list[tuple[int, dict]] = []

    async def publish(self, telegram_id: int, payload: dict) -> None:
        self.events.append((telegram_id, payload))


class _Run:
    """Прогон с замком, как у менеджера."""

    def __init__(self, client: object) -> None:
        self.lock = asyncio.Lock()
        self.client = client
        self.account_id = 1
        self.telegram_id = 5


class _Manager:
    """Отдаёт один и тот же прогон и по Telegram, и по аккаунту."""

    def __init__(self, run: _Run) -> None:
        self._run = run

    def ready_run(self, telegram_id: int):
        del telegram_id
        return self._run

    def run_for_account(self, account_id: int):
        del account_id
        return self._run


def _sender(client: object, returned: object):
    """Подменяет отправку уже принятым ответом opcode 64."""

    async def send_message(chat_id, text=None, reply_to=None, attachments=None):
        del chat_id, text, reply_to, attachments
        return returned

    client.send_message = send_message
    client.is_connected = True
    return client


def _history(client: object, pages: list):
    """История MAX. Страницы отдаются по очереди, потом повторяется последняя."""

    async def fetch_history(chat_id, backward=40, from_time=None):
        del chat_id, backward, from_time
        if pages:
            return pages.pop(0)
        return []

    client.fetch_history = fetch_history


def _desk(client: object, tmp_path, hub: _Hub | None = None):
    """Mini App, подключённая к мосту. Слушатель opcode 64 ставится в конструкторе."""
    bridge, links, bot = _bridge()
    run = _Run(client)
    service = MiniAppService(
        None,
        _Manager(run),
        bridge,
        hub,
        MediaCache(str(tmp_path)),
    )
    return service, bridge, links, bot, run


def _texts(page: dict) -> list[str]:
    return [item["text"] for item in page["messages"]]


async def test_topic_send_updates_the_list_and_the_feed(
    tmp_path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Ответ из темы виден в превью и в ленте, даже если история MAX его ещё не отдала."""
    caplog.set_level(logging.INFO, logger="max_bridge")
    older = _message(40, "п", sender=7, moment=_MOMENT - 60_000)
    sent = _message(41, "т", sender=7, moment=_MOMENT)
    client = _sender(_client(), sent)
    _history(client, [[older], [older]])
    hub = _Hub()
    service, bridge, _links, bot, _run = _desk(client, tmp_path, hub)

    await bridge.forward_telegram_message(client, 1, 100, _telegram(900, "т", None))

    assert bot.sent == []
    assert client.chats[0].last_message is sent
    assert present_chat(client, client.chats[0])["preview"] == "Вы: т"
    assert hub.events[0][0] == 5
    assert hub.events[0][1]["type"] == "message"
    assert hub.events[0][1]["message"]["text"] == "т"
    assert hub.events[0][1]["message"]["own"] is True
    assert hub.events[0][1]["message"]["id"] == "41"
    page = await service.messages(5, 100, None)
    assert _texts(page) == ["п", "т"]
    assert page["hasMore"] is False
    assert (
        "[Bridge] событие decision=delivered reason=topic_own "
        "path=miniapp chat=100 max_message=41 target=socket"
    ) in caplog.text
    assert "reason=sent_history" in caplog.text
    again = await service.messages(5, 100, None)
    assert _texts(again) == ["п", "т"]
    assert [item["id"] for item in again["messages"]].count("41") == 1


async def test_history_that_already_has_the_topic_message_is_not_duplicated(tmp_path) -> None:
    """Когда MAX уже вернул сообщение, журнал не добавляет вторую копию."""
    sent = _message(41, "т", sender=7, moment=_MOMENT)
    older = _message(40, "п", sender=8, moment=_MOMENT - 60_000)
    client = _sender(_client(), sent)
    _history(client, [[older, sent]])
    service, bridge, _links, _bot, _run = _desk(client, tmp_path, _Hub())
    await bridge.forward_telegram_message(client, 1, 100, _telegram(900, "т", None))
    page = await service.messages(5, 100, None)
    assert [item["id"] for item in page["messages"]].count("41") == 1
    assert _texts(page) == ["п", "т"]


async def test_older_page_does_not_pull_a_newer_sent_message(tmp_path) -> None:
    """Листание вверх не подмешивает свежую свою отправку к старой странице."""
    sent = _message(41, "т", sender=7, moment=_MOMENT)
    older = _message(40, "п", sender=8, moment=_MOMENT - 60_000)
    client = _sender(_client(), sent)
    _history(client, [[older]])
    service, bridge, _links, _bot, _run = _desk(client, tmp_path, _Hub())
    await bridge.forward_telegram_message(client, 1, 100, _telegram(900, "т", None))
    page = await service.messages(5, 100, _MOMENT)
    assert _texts(page) == ["п"]


async def test_topic_edit_is_pushed_to_the_open_chat(
    tmp_path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Правка в теме приходит в Mini App как edit, без второй отправки в MAX."""
    caplog.set_level(logging.INFO, logger="max_bridge")
    edited = _message(41, "тт", sender=7, moment=_MOMENT)
    client = _client()

    async def get_message(chat_id, message_id):
        del chat_id
        return _message(message_id, "т", sender=7, moment=_MOMENT)

    async def edit_message(chat_id, message_id, text=None):
        del chat_id, message_id, text
        return edited

    client.get_message = get_message
    client.edit_message = edit_message
    hub = _Hub()
    service, bridge, links, _bot, _run = _desk(client, tmp_path, hub)
    del service
    links.pairs.append((41, -100, 900, MessageDirection.OUTGOING))
    await bridge.forward_telegram_edit(client, 1, _telegram(900, "тт", None))
    assert hub.events[0][1]["type"] == "edit"
    assert hub.events[0][1]["message"]["text"] == "тт"
    assert "reason=topic_edit" in caplog.text


async def test_webapp_send_stays_single_and_lands_in_history(
    tmp_path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Отправка из Mini App по-прежнему одна в теме и одна в ленте."""
    caplog.set_level(logging.INFO, logger="max_bridge")
    sent = _message(60, "привет", sender=7, moment=_MOMENT)
    client = _sender(_client(), sent)
    _history(client, [[], [sent]])
    hub = _Hub()
    service, _bridge_obj, _links, bot, _run = _desk(client, tmp_path, hub)
    body = await service.send(5, 100, "привет", None, [], None, None)
    assert body["id"] == "60"
    assert body["own"] is True
    assert len(bot.sent) == 1
    assert bot.sent[0]["text"] == "Вы:\nпривет"
    assert len(hub.events) == 1
    assert hub.events[0][1]["message"]["id"] == "60"
    hidden = await service.messages(5, 100, None)
    assert _texts(hidden) == ["привет"]
    visible = await service.messages(5, 100, None)
    assert [item["id"] for item in visible["messages"]].count("60") == 1
    assert "reason=webapp_own" in caplog.text
    assert "path=miniapp" in caplog.text
    assert "target=forum:-100:thread=17" in caplog.text


async def test_other_device_and_inbound_are_pushed(
    tmp_path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Opcode 128 со своего другого устройства и чужое входящее оба попадают в сокет."""
    caplog.set_level(logging.INFO, logger="max_bridge")
    client = _client()
    hub = _Hub()
    service, _bridge_obj, _links, _bot, run = _desk(client, tmp_path, hub)
    own = _message(70, "с телефона", sender=7, moment=_MOMENT)
    incoming = _message(71, "ответ", sender=8, moment=_MOMENT + 1000)
    await service.on_message(run, client, own)
    await service.on_message(run, client, incoming)
    assert [event[1]["message"]["text"] for event in hub.events] == ["с телефона", "ответ"]
    assert hub.events[0][1]["message"]["own"] is True
    assert hub.events[1][1]["message"]["own"] is False
    assert client.chats[0].last_message is incoming
    assert "reason=max_device" in caplog.text
    assert "reason=inbound" in caplog.text


async def test_echo_of_a_topic_send_is_marked_and_not_a_second_preview(
    tmp_path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Поздний opcode 128 на свою отправку не заводит вторую копию в истории."""
    caplog.set_level(logging.INFO, logger="max_bridge")
    sent = _message(41, "т", sender=7, moment=_MOMENT)
    client = _sender(_client(), sent)
    _history(client, [[]])
    hub = _Hub()
    service, bridge, _links, bot, run = _desk(client, tmp_path, hub)
    await bridge.forward_telegram_message(client, 1, 100, _telegram(900, "т", None))
    await service.on_message(run, client, sent)
    assert bot.sent == []
    assert len(hub.events) == 2
    assert hub.events[0][1]["message"]["id"] == hub.events[1][1]["message"]["id"]
    page = await service.messages(5, 100, None)
    assert [item["id"] for item in page["messages"]].count("41") == 1
    assert "reason=echo" in caplog.text
