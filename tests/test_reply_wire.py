"""Сериализация link ответа: снежинка строкой и chatId, как у входящего кадра."""

import json
import logging

import pytest
from pymax.api.messages.payloads import ReplyLink, SendMessagePayload, SendMessagePayloadMessage

from app.max_runtime.reply_wire import (
    link_shape,
    log_inbound_reply,
    outgoing_reply_link,
    rewrite_reply_link,
)


def test_pymax_reply_link_starts_as_an_int_without_chat() -> None:
    payload = SendMessagePayload(
        chat_id=672229340,
        message=SendMessagePayloadMessage(
            text="секрет",
            cid=1,
            elements=[],
            attaches=[],
            link=ReplyLink(message_id=116762160362694583),
        ),
    ).to_payload()
    assert payload["message"]["link"] == {"type": "REPLY", "messageId": 116762160362694583}


def test_outgoing_reply_uses_a_string_id_and_chat_id() -> None:
    payload = SendMessagePayload(
        chat_id=672229340,
        message=SendMessagePayloadMessage(
            text="секрет",
            cid=1,
            elements=[],
            attaches=[],
            link=ReplyLink(message_id=116762160362694583),
        ),
    ).to_payload()
    link = rewrite_reply_link(payload)
    assert link == outgoing_reply_link(116762160362694583, 672229340)
    assert link == {
        "type": "REPLY",
        "messageId": "116762160362694583",
        "chatId": 672229340,
    }
    assert isinstance(link["messageId"], str)
    assert "секрет" not in json.dumps(link_shape(link), ensure_ascii=False)
    assert payload["message"]["text"] == "секрет"
    assert payload["message"]["link"] is link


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
                "chatId": 5,
                "message": {
                    "id": "11",
                    "text": "секрет входящий",
                    "link": {
                        "type": "REPLY",
                        "messageId": "10",
                        "chatId": 5,
                        "message": {"id": "10", "text": "было"},
                    },
                },
            },
        },
    )()
    log_inbound_reply(frame)
    text = caplog.text
    assert "MAX reply inbound raw" in text
    assert "opcode=128" in text
    assert "секрет" not in text
    assert "было" not in text
    assert '"t": "str"' in text or "'t': 'str'" in text
