"""Разбор реакций и HTTP для Mini App."""

from types import SimpleNamespace

import pytest
from pymax.types.domain.message import ReactionCounter, ReactionInfo

from app.webapp.reactions import (
    _parse_allowed_payload,
    allowed_reactions,
    present_reaction_event,
    present_reactions,
    toggle_reaction,
)


def test_present_reactions_empty() -> None:
    assert present_reactions(None) == {"chips": [], "mine": None}


def test_present_reactions_with_user_ids() -> None:
    counter = ReactionCounter.model_validate(
        {"reaction": "👍", "count": 2, "userIds": [10, 20]},
    )
    info = ReactionInfo(
        total_count=2,
        counters=[counter],
        your_reaction=None,
    )
    body = present_reactions(info)
    assert body["chips"][0]["userIds"] == ["10", "20"]


def test_present_reactions_counters() -> None:
    info = ReactionInfo(
        total_count=3,
        counters=[
            ReactionCounter(reaction="👍", count=2),
            ReactionCounter(reaction="❤️", count=1),
        ],
        your_reaction="👍",
    )
    assert present_reactions(info) == {
        "chips": [{"emoji": "👍", "count": 2}, {"emoji": "❤️", "count": 1}],
        "mine": "👍",
    }


def test_present_reaction_event() -> None:
    event = SimpleNamespace(
        chat_id=9,
        message_id=4,
        counters=[ReactionCounter(reaction="🔥", count=1)],
        total_count=1,
        your_reaction=None,
    )
    body = present_reaction_event(event)
    assert body["chatId"] == "9"
    assert body["messageId"] == "4"
    assert body["reactions"]["chips"] == [{"emoji": "🔥", "count": 1}]


def test_parse_allowed_payload_shapes() -> None:
    payload = {
        "reactionsSettings": {
            "availableReactions": [
                {"id": "👍"},
                {"id": "❤️"},
            ],
        },
    }
    assert _parse_allowed_payload(payload) == ["👍", "❤️"]


class _Client:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int, int, str | None]] = []
        self._app = None

    async def add_reaction(self, *, chat_id: int, message_id: int, reaction: str):
        self.calls.append(("add", chat_id, message_id, reaction))
        return ReactionInfo(
            counters=[ReactionCounter(reaction=reaction, count=1)],
            your_reaction=reaction,
        )

    async def remove_reaction(self, *, chat_id: int, message_id: int):
        self.calls.append(("remove", chat_id, message_id, None))
        return ReactionInfo(counters=[], your_reaction=None)


@pytest.mark.asyncio
async def test_toggle_same_emoji_removes() -> None:
    client = _Client()
    body = await toggle_reaction(client, 1, 2, "👍", current_mine="👍")
    assert body == {"chips": [], "mine": None}
    assert client.calls == [("remove", 1, 2, None)]


@pytest.mark.asyncio
async def test_allowed_reactions_fallback() -> None:
    items = await allowed_reactions(SimpleNamespace(_app=None), 1)
    assert "👍" in items
    assert len(items) >= 5
