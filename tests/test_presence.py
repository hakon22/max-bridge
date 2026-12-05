"""CONTACT_PRESENCE и NOTIF_PRESENCE для шапки диалога."""

from types import SimpleNamespace

import pytest
from pymax.protocol import Opcode
from pymax.types.domain import Presence

from app.webapp.presence import (
    dialog_peer_id,
    fetch_contact_presence,
    normalize_seen_ms,
    presence_from_event,
    present_presence,
    snapshot_from_presence,
)


def test_normalize_seen_ms_seconds() -> None:
    assert normalize_seen_ms(1_700_000_000) == 1_700_000_000_000


def test_normalize_seen_ms_already_ms() -> None:
    assert normalize_seen_ms(1_700_000_000_123) == 1_700_000_000_123


def test_snapshot_online_when_status_one() -> None:
    row = snapshot_from_presence(8, Presence(seen=1_700_000_000_000, status=1))
    assert row.online is True
    assert row.hidden is False


def test_snapshot_hidden_without_fields() -> None:
    row = snapshot_from_presence(8, Presence())
    assert row.online is False
    assert row.hidden is True


def test_snapshot_offline_with_seen() -> None:
    row = snapshot_from_presence(8, Presence(seen=1_700_000_000_000, status=None))
    assert row.online is False
    assert row.seen_ms == 1_700_000_000_000
    assert row.hidden is False


def test_present_presence_json_ids() -> None:
    snapshot = snapshot_from_presence(8, Presence(seen=1, status=1))
    body = present_presence(10, snapshot)
    assert body["chatId"] == "10"
    assert body["userId"] == "8"
    assert body["online"] is True


def test_dialog_peer_id_picks_other_participant() -> None:
    client = SimpleNamespace(
        me=SimpleNamespace(contact=SimpleNamespace(id=7)),
        chats=[
            SimpleNamespace(
                id=10,
                type=SimpleNamespace(value="DIALOG"),
                participants={7: 1, 8: 2},
            )
        ],
    )
    assert dialog_peer_id(client, 10) == 8


def test_presence_from_event() -> None:
    event = SimpleNamespace(user_id=8, presence=Presence(seen=5, status=1))
    row = presence_from_event(event)
    assert row is not None
    assert row.user_id == 8
    assert row.online is True


@pytest.mark.asyncio
async def test_fetch_contact_presence_parses_opcode_35() -> None:
    captured: dict = {}

    async def invoke(opcode, payload):
        captured["opcode"] = opcode
        captured["payload"] = payload
        return SimpleNamespace(
            payload={
                "presence": {"8": {"seen": 1_700_000_000_000, "status": 1}},
                "time": 1_700_000_100_000,
            }
        )

    client = SimpleNamespace(_app=SimpleNamespace(invoke=invoke))
    found = await fetch_contact_presence(client, [8])
    assert captured["opcode"] == Opcode.CONTACT_PRESENCE
    assert captured["payload"] == {"contactIds": [8]}
    assert found[8].online is True
