"""Догрузка реакций к странице истории."""

from types import SimpleNamespace

import pytest
from pymax.types.domain.message import ReactionCounter, ReactionInfo

from app.webapp.reactions import hydrate_message_reactions


@pytest.mark.asyncio
async def test_hydrate_message_reactions_merges_batch() -> None:
    messages = [
        SimpleNamespace(id=1, reaction_info=None),
        SimpleNamespace(id=2, reaction_info=None),
    ]
    info = ReactionInfo(
        counters=[ReactionCounter(reaction="👍", count=2)],
        your_reaction="👍",
        total_count=2,
    )

    async def get_reactions(chat_id: int, message_ids: list[int]):
        assert chat_id == 9
        assert message_ids == [1, 2]
        return {"1": info}

    client = SimpleNamespace(get_reactions=get_reactions)
    await hydrate_message_reactions(client, 9, messages)
    assert messages[0].reaction_info is info
    assert messages[1].reaction_info is None


@pytest.mark.asyncio
async def test_hydrate_message_reactions_failure_is_silent() -> None:
    messages = [SimpleNamespace(id=1, reaction_info=None)]

    async def get_reactions(chat_id: int, message_ids: list[int]):
        del chat_id, message_ids
        raise RuntimeError("max down")

    client = SimpleNamespace(get_reactions=get_reactions)
    await hydrate_message_reactions(client, 9, messages)
    assert messages[0].reaction_info is None
