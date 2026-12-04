"""Сериализация link ответа: messageId — int64, в диалоге chatId равен 0."""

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
    log_reply_result,
    outgoing_reply_link,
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


def test_group_reply_keeps_an_int_id_and_omits_chat_id() -> None:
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
    link = rewrite_reply_link(payload, dialog=False)
    assert link == outgoing_reply_link(_SNOWFLAKE, dialog=False)
    assert link == {"type": "REPLY", "messageId": _SNOWFLAKE}
    assert isinstance(link["messageId"], int)
    assert "chatId" not in link
    assert payload["message"]["link"] is link
    assert "link" not in payload
    shape = json.dumps(link_shape(payload), ensure_ascii=False)
    assert "секрет" not in shape
    assert '"messageId"' in shape
    assert shape.index('"message"') < shape.index('"link"')


def test_dialog_reply_uses_chat_id_zero() -> None:
    payload = {
        "userId": 1332044796,
        "chatId": 672229340,
        "message": {
            "text": "секрет",
            "link": {"type": "REPLY", "messageId": str(_SNOWFLAKE)},
        },
    }
    link = rewrite_reply_link(payload, dialog=True)
    assert link == {
        "type": "REPLY",
        "messageId": _SNOWFLAKE,
        "chatId": 0,
    }
    assert isinstance(link["messageId"], int)
    assert link["chatId"] == 0
    assert payload["message"]["link"] is link
    assert "секрет" not in json.dumps(link_shape(payload), ensure_ascii=False)


def test_short_reply_id_stays_an_int() -> None:
    assert outgoing_reply_link(44, dialog=False) == {"type": "REPLY", "messageId": 44}
    assert outgoing_reply_link(44, dialog=True)["chatId"] == 0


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
                        "chatId": 0,
                        "message": {
                            "id": 117729757062133018,
                            "time": 1,
                            "type": "USER",
                            "sender": 618997018,
                            "cid": 2,
                            "text": "было",
                            "attaches": [],
                        },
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
    assert '"v": 0' in text
    assert "117729757062133018" in text
    assert "секрет" not in text
    assert "было" not in text


def test_empty_response_link_is_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="max_bridge")
    log_reply_result(64, "null", '{"chatId": {"v": 1, "t": "int"}}')
    assert "MAX выбросил связь ответа" in caplog.text
    assert "link=null" in caplog.text
    warning = [record for record in caplog.records if record.levelname == "WARNING"]
    assert warning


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
