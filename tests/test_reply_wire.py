"""Варианты link ответа и лог кадра без текста переписки."""

import asyncio
import json
import logging
from types import SimpleNamespace

import pytest
from pymax.api.messages.payloads import ReplyLink, SendMessagePayload, SendMessagePayloadMessage
from pymax.exceptions import ApiError

from app.max_runtime.reply_wire import (
    apply_reply_variant,
    client_ready,
    fallback_quote,
    link_shape,
    log_inbound_reply,
    log_reply_result,
    message_from_notice,
    reply_link_variant,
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


def _reply_payload() -> dict:
    return SendMessagePayload(
        chat_id=672229340,
        message=SendMessagePayloadMessage(
            text="секрет",
            cid=1,
            elements=[],
            attaches=[],
            link=ReplyLink(message_id=_SNOWFLAKE),
        ),
        notify=True,
    ).to_payload()


def test_native_variant_does_not_touch_the_pymax_frame() -> None:
    payload = _reply_payload()
    original = dict(payload["message"]["link"])
    link = apply_reply_variant(payload, "native")
    assert link == original
    assert payload["message"]["link"] == {"type": "REPLY", "messageId": _SNOWFLAKE}
    assert "link" not in payload


def test_no_chat_keeps_an_int_id_inside_message() -> None:
    payload = _reply_payload()
    link = apply_reply_variant(payload, "no_chat")
    assert link == {"type": "REPLY", "messageId": _SNOWFLAKE}
    assert isinstance(link["messageId"], int)
    assert payload["message"]["link"] is link
    assert "link" not in payload
    shape = json.dumps(link_shape(payload), ensure_ascii=False)
    assert "секрет" not in shape
    assert '"text": "<redacted len=6>"' in shape
    assert '"elements": []' in shape
    assert '"messageId"' in shape
    assert shape.index('"message"') < shape.index('"link"')


def test_chat_variants_and_top_level_link() -> None:
    dialog = _reply_payload()
    assert apply_reply_variant(dialog, "chat_dialog") == {
        "type": "REPLY",
        "messageId": _SNOWFLAKE,
        "chatId": 672229340,
    }
    zero = _reply_payload()
    assert apply_reply_variant(zero, "chat0")["chatId"] == 0
    string_id = _reply_payload()
    assert apply_reply_variant(string_id, "msgid_str")["messageId"] == str(_SNOWFLAKE)
    topped = _reply_payload()
    link = apply_reply_variant(topped, "top")
    assert link == {"type": "REPLY", "messageId": _SNOWFLAKE}
    assert "link" not in topped["message"]
    assert topped["link"] is link


def test_forward_link_is_not_rewritten() -> None:
    payload = {"chatId": 1, "message": {"link": {"type": "FORWARD", "messageId": "9"}}}
    assert apply_reply_variant(payload, "no_chat") is None
    assert payload["message"]["link"]["messageId"] == "9"


def test_unknown_variant_name_falls_back_to_native(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_REPLY_LINK_VARIANT", "nope")
    assert reply_link_variant() == "native"
    monkeypatch.setenv("MAX_REPLY_LINK_VARIANT", "no_chat")
    assert reply_link_variant() == "no_chat"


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


async def test_reply_disconnect_is_not_retried() -> None:
    calls = {"count": 0}

    class Client:
        async def send_message(self, chat_id, text=None, reply_to=None, attachments=None):
            del chat_id, text, reply_to, attachments
            calls["count"] += 1
            raise ConnectionError("Not connected to the server")

    with pytest.raises(ConnectionError):
        await send_message_keeping_text(
            Client(),
            chat_id=1,
            text="ответ",
            reply_to=_SNOWFLAKE,
            attachments=None,
            quote="↩ Аня: было",
        )
    assert calls["count"] == 1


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


async def test_send_waits_for_session_and_posts_once() -> None:
    state = {"ready": False, "calls": 0}

    class Client:
        @property
        def _app(self) -> object:
            return SimpleNamespace(
                started=state["ready"],
                connection=SimpleNamespace(is_open=state["ready"]),
            )

        async def send_message(self, chat_id, text=None, reply_to=None, attachments=None):
            del chat_id, text, reply_to, attachments
            state["calls"] += 1
            return SimpleNamespace(id=3)

    async def heal() -> None:
        await asyncio.sleep(0.05)
        state["ready"] = True

    asyncio.create_task(heal())
    sent = await send_message_keeping_text(
        Client(),
        chat_id=1,
        text="привет",
        reply_to=None,
        attachments=None,
    )
    assert sent.id == 3
    assert state["calls"] == 1


async def test_send_does_not_post_when_session_never_returns(monkeypatch) -> None:
    calls = {"count": 0}

    async def never_ready(client, timeout=30.0):
        del client, timeout
        return False

    monkeypatch.setattr(
        "app.max_runtime.reply_wire.wait_max_session_before_send",
        never_ready,
    )

    class Client:
        async def send_message(self, chat_id, text=None, reply_to=None, attachments=None):
            del chat_id, text, reply_to, attachments
            calls["count"] += 1
            return SimpleNamespace(id=1)

    with pytest.raises(ConnectionError):
        await send_message_keeping_text(
            Client(),
            chat_id=1,
            text="привет",
            reply_to=None,
            attachments=None,
        )
    assert calls["count"] == 0


async def test_disconnect_during_send_is_not_retried() -> None:
    calls = {"count": 0}

    class Client:
        async def send_message(self, chat_id, text=None, reply_to=None, attachments=None):
            del chat_id, text, reply_to, attachments
            calls["count"] += 1
            raise ConnectionError("Not connected to the server")

    with pytest.raises(ConnectionError):
        await send_message_keeping_text(
            Client(),
            chat_id=1,
            text="привет",
            reply_to=None,
            attachments=None,
        )
    assert calls["count"] == 1


def test_opcode_128_notice_keeps_the_nested_message_id() -> None:
    frame = SimpleNamespace(
        opcode=128,
        payload={
            "chatId": 672229340,
            "message": {
                "id": _SNOWFLAKE,
                "text": "привет",
                "time": 20,
                "type": "USER",
                "sender": 8,
            },
        },
    )
    message = message_from_notice(frame)
    assert message is not None
    assert message.id == _SNOWFLAKE
    assert message.chat_id == 672229340
    assert message_from_notice(SimpleNamespace(opcode=64, payload={})) is None
