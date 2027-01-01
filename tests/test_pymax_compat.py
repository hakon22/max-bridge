"""Патч схем PyMax: стикер без time, CALLBACK без intent, пересборка LoginResponse."""

from pymax.types.domain.attachments.keyboards.inline import CallbackButton
from pymax.types.domain.attachments.sticker import StickerAttachment
from pymax.types.domain.chat import Chat
from pymax.types.domain.login import LoginResponse
from pymax.types.domain.message import Message

from app.webapp import pymax_compat
from app.webapp.pymax_compat import relax_incoming_models

STICKER_ATTACH = {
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

INLINE_KEYBOARD_ATTACH = {
    "_type": "INLINE_KEYBOARD",
    "callbackId": "cb1",
    "keyboard": {
        "buttons": [[{"type": "CALLBACK", "text": "OK", "payload": "p1"}]],
    },
}

MINIMAL_LAST_MESSAGE = {
    "id": 11,
    "chatId": 22,
    "sender": 33,
    "time": 1_700_000_000_000,
    "type": "USER",
}

MINIMAL_CHAT = {
    "id": 22,
    "type": "DIALOG",
    "status": "ACTIVE",
    "owner": 33,
    "lastMessage": {**MINIMAL_LAST_MESSAGE, "attaches": [STICKER_ATTACH]},
}


def test_login_response_parses_chat_with_sticker_without_time() -> None:
    login = LoginResponse.model_validate({"chats": [MINIMAL_CHAT]})
    attach = login.chats[0].last_message.attaches[0]
    assert attach.time == 0


def test_message_parses_inline_keyboard_callback_without_intent() -> None:
    message = Message.model_validate(
        {
            **MINIMAL_LAST_MESSAGE,
            "attaches": [INLINE_KEYBOARD_ATTACH],
        }
    )
    row = message.attaches[0].keyboard.buttons[0]
    button = row[0]
    assert isinstance(button, CallbackButton)
    assert button.intent is None


def test_relax_incoming_models_is_idempotent() -> None:
    relax_incoming_models()
    relax_incoming_models()
    assert StickerAttachment.model_fields["time"].default == 0
    assert CallbackButton.model_fields["intent"].default is None
    LoginResponse.model_validate({"chats": [MINIMAL_CHAT]})
    Message.model_validate(
        {**MINIMAL_LAST_MESSAGE, "attaches": [INLINE_KEYBOARD_ATTACH]},
    )


def test_module_import_applies_patch() -> None:
    assert pymax_compat._PATCHED is True


def test_chat_keeps_short_last_message_from_the_list() -> None:
    chat = Chat.model_validate(
        {
            "id": 619000111,
            "type": "DIALOG",
            "status": "ACTIVE",
            "owner": 618997018,
            "lastEventTime": 1_734_567_890_123,
            "newMessages": 1,
            "title": "AG",
            "lastMessage": {
                "text": "Заставили?",
                "time": 1_734_567_890_123,
                "sender": 999,
            },
        }
    )
    assert chat.id == 619000111
    assert chat.last_message is None
    assert chat.messages_count == 1
