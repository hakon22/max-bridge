"""Сериализация link ответа: messageId остаётся int64, chatId — id чата, не userId."""

import asyncio
import json
import logging
from types import SimpleNamespace

import pytest
from pymax.api.messages.payloads import ReplyLink, SendMessagePayload, SendMessagePayloadMessage
from pymax.exceptions import ApiError

from app.max_runtime.reply_wire import (
    client_ready,
    fallback_quote,
    link_shape,
    log_inbound_reply,
    outgoing_reply_link,
    resolve_reply_chat_id,
    rewrite_reply_link,
    send_message_keeping_text,
)

_SNOWFLAKE = 116762160362694583


def test_pymax_reply_link_starts_as_an_int_without_chat() -> None:
    payload = SendMessagePayload(
        chat_id=672229340,
        message=SendMessagePayloadMessage(
            text="секрет",
            cid=1,
            elements=[],
            attaches=[],
            link=ReplyLink(message_id=_SNOWFLAKE),
        ),
    ).to_payload()
    assert payload["message"]["link"] == {"type": "REPLY", "messageId": _SNOWFLAKE}
    assert isinstance(payload["message"]["link"]["messageId"], int)


def test_outgoing_reply_keeps_an_int_id_and_the_chat_id() -> None:
    payload = SendMessagePayload(
        chat_id=672229340,
        message=SendMessagePayloadMessage(
            text="секрет",
            cid=1,
            elements=[],
            attaches=[],
            link=ReplyLink(message_id=_SNOWFLAKE),
        ),
    ).to_payload()
    link = rewrite_reply_link(payload)
    assert link == outgoing_reply_link(_SNOWFLAKE, 672229340)
    assert link == {
        "type": "REPLY",
        "messageId": _SNOWFLAKE,
        "chatId": 672229340,
    }
    assert isinstance(link["messageId"], int)
    assert isinstance(link["chatId"], int)
    assert "секрет" not in json.dumps(link_shape(link), ensure_ascii=False)
    assert payload["message"]["text"] == "секрет"
    assert payload["message"]["link"] is link


def test_dialog_chat_id_is_not_the_peer_user_id() -> None:
    payload = {
        "userId": 1332044796,
        "chatId": 672229340,
        "message": {"link": {"type": "REPLY", "messageId": str(_SNOWFLAKE)}},
    }
    assert resolve_reply_chat_id(payload) == 672229340
    link = rewrite_reply_link(payload)
    assert link is not None
    assert link["chatId"] == 672229340
    assert link["messageId"] == _SNOWFLAKE
    assert isinstance(link["messageId"], int)
    bare = {"userId": 1332044796, "message": {"link": {"type": "REPLY", "messageId": 15}}}
    assert resolve_reply_chat_id(bare) is None
    assert "chatId" not in (rewrite_reply_link(bare) or {})


def test_short_reply_id_stays_an_int() -> None:
    assert outgoing_reply_link(44, 7) == {"type": "REPLY", "messageId": 44, "chatId": 7}


def test_forward_link_is_not_rewritten() -> None:
    payload = {"chatId": 1, "message": {"link": {"type": "FORWARD", "messageId": "9"}}}
    assert rewrite_reply_link(payload) is None
    assert payload["message"]["link"]["messageId"] == "9"


def test_inbound_reply_link_is_logged_without_text(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="max_bridge")
    frame = type(
        "Frame",
        (),
        {
            "opcode": 128,
            "payload": {
                "chatId": 672229340,
                "userId": 1332044796,
                "message": {
                    "id": 11,
                    "text": "секрет входящий",
                    "link": {
                        "type": "REPLY",
                        "messageId": _SNOWFLAKE,
                        "chatId": 672229340,
                        "message": {"id": 10, "text": "было"},
                    },
                },
            },
        },
    )()
    log_inbound_reply(frame)
    text = caplog.text
    assert "MAX reply inbound raw" in text
    assert "opcode=128" in text
    assert '"t": "int"' in text
    assert "секрет" not in text
    assert "было" not in text
    assert str(_SNOWFLAKE) in text


def test_client_without_a_runtime_is_ready_to_send() -> None:
    assert client_ready(SimpleNamespace()) is True
    assert client_ready(SimpleNamespace(is_connected=False)) is False


async def test_rejected_reply_waits_for_reconnect_and_keeps_the_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="max_bridge")
    state = {"connected": True, "calls": []}

    class Client:
        @property
        def is_connected(self) -> bool:
            return state["connected"]

        async def send_message(self, chat_id, text=None, reply_to=None, attachments=None):
            del chat_id, attachments
            state["calls"].append((text, reply_to))
            if reply_to is not None:
                state["connected"] = False

                async def restore() -> None:
                    await asyncio.sleep(0.05)
                    state["connected"] = True

                asyncio.create_task(restore())
                raise ApiError(
                    opcode=64,
                    error="proto.payload",
                    message="Expected number at 96",
                    title="Ошибка валидации",
                )
            return SimpleNamespace(id=9)

    sent = await send_message_keeping_text(
        Client(),
        chat_id=672229340,
        text="qqq",
        reply_to=_SNOWFLAKE,
        attachments=None,
        quote=fallback_quote("Аня", "было"),
    )
    assert sent.id == 9
    assert state["calls"] == [
        ("qqq", _SNOWFLAKE),
        ("↩ Аня: было\nqqq", None),
    ]
    assert "MAX не принял ответ" in caplog.text
    assert "qqq" not in caplog.text
    assert "было" not in caplog.text


async def test_unrelated_api_error_is_not_resent() -> None:
    class Client:
        async def send_message(self, chat_id, text=None, reply_to=None, attachments=None):
            del chat_id, text, reply_to, attachments
            raise ApiError(opcode=64, error="chat.denied", message="нет доступа")

    with pytest.raises(ApiError):
        await send_message_keeping_text(
            Client(),
            chat_id=1,
            text="ответ",
            reply_to=4,
            attachments=None,
            quote="↩ Аня: было",
        )
