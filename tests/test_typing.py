"""Входящий набор текста MAX уходит только в Mini App этого аккаунта."""

from types import SimpleNamespace

import pytest

from app.media_cache import MediaCache
from app.webapp.service import MiniAppService
from app.webapp.typing import present_typing
from tests.test_sent_sync import _Hub, _Manager, _Run


def _client(me: int = 7):
    return SimpleNamespace(
        me=SimpleNamespace(contact=SimpleNamespace(id=me, names=[])),
        contacts=[
            SimpleNamespace(
                id=8,
                names=[SimpleNamespace(name="Вася", first_name=None, last_name=None)],
            )
        ],
    )


def test_present_typing_skips_own_and_keeps_peer_name() -> None:
    client = _client()
    own = present_typing(SimpleNamespace(chat_id=100, user_id=7), client)
    peer = present_typing(SimpleNamespace(chat_id=100, user_id=8), client)
    assert own is None
    assert peer == {
        "type": "typing",
        "chatId": "100",
        "userId": "8",
        "name": "Вася",
    }


@pytest.mark.asyncio
async def test_typing_reaches_only_this_account(tmp_path) -> None:
    hub = _Hub()
    client = _client()
    run = _Run(client)
    service = MiniAppService(None, _Manager(run), None, hub, MediaCache(str(tmp_path)))
    await service.on_typing(run, SimpleNamespace(chat_id=100, user_id=8))
    await service.on_typing(run, SimpleNamespace(chat_id=100, user_id=7))
    assert hub.events == [
        (
            5,
            {
                "type": "typing",
                "chatId": "100",
                "userId": "8",
                "name": "Вася",
            },
        )
    ]
