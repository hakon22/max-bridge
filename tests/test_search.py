"""Поиск сообщений: свёртка, изоляция аккаунта и страницы."""

import asyncio
from types import SimpleNamespace

import pytest

from app.media_cache import MediaCache
from app.webapp.search import fold_search, like_needle, snippet_of
from app.webapp.service import MiniAppService, WebAppError


class _Index:
    """Индекс в памяти с тем же контрактом, что у репозитория."""

    def __init__(self) -> None:
        self.rows: list[dict] = []
        self.users = {
            5: SimpleNamespace(id=10),
            8: SimpleNamespace(id=20),
        }
        self.accounts = {
            10: SimpleNamespace(id=1),
            20: SimpleNamespace(id=2),
        }

    async def get_user_by_telegram_id(self, telegram_id: int):
        return self.users.get(telegram_id)

    async def get_max_account_by_user_id(self, user_id: int):
        return self.accounts.get(user_id)

    async def remember_search_messages(self, account_id: int, rows: list[dict]) -> None:
        for row in rows:
            self.rows = [
                item
                for item in self.rows
                if not (
                    item["account_id"] == account_id
                    and item["chat_id"] == row["chat_id"]
                    and item["message_id"] == row["message_id"]
                )
            ]
            self.rows.append(
                {
                    "account_id": account_id,
                    "chat_id": row["chat_id"],
                    "message_id": row["message_id"],
                    "sent_ms": row["sent_ms"],
                    "text": row["text"],
                    "search_text": fold_search(row["text"]),
                }
            )

    async def search_stored_messages(
        self,
        account_id: int,
        query: str,
        *,
        chat_id: int | None,
        before_ms: int | None,
        before_id: int | None,
        limit: int,
    ):
        needle = fold_search(query.strip())
        matched = [
            row
            for row in self.rows
            if row["account_id"] == account_id
            and needle in row["search_text"]
            and (chat_id is None or row["chat_id"] == chat_id)
        ]
        matched.sort(key=lambda row: (row["sent_ms"], row["message_id"]), reverse=True)
        total = len(matched)
        if before_ms is not None and before_id is not None:
            matched = [
                row
                for row in matched
                if row["sent_ms"] < before_ms
                or (row["sent_ms"] == before_ms and row["message_id"] < before_id)
            ]
        page = [
            SimpleNamespace(
                max_chat_id=row["chat_id"],
                max_message_id=row["message_id"],
                sent_ms=row["sent_ms"],
                text=row["text"],
            )
            for row in matched[:limit]
        ]
        return page, total

    async def chat_titles_for_account(self, account_id: int, chat_ids: list[int]):
        del account_id, chat_ids
        return {100: "Анна", 200: "Работа"}


class _Hub:
    async def publish(self, telegram_id: int, payload: dict) -> None:
        del telegram_id, payload


class _Run:
    def __init__(self, account_id: int) -> None:
        self.lock = asyncio.Lock()
        self.client = SimpleNamespace(chats=[], fetch_history=self._history)
        self.account_id = account_id
        self.telegram_id = 5 if account_id == 1 else 8

    async def _history(self, chat_id: int, backward: int = 40, from_time=None):
        del chat_id, backward, from_time
        return []


class _Manager:
    def __init__(self, runs: dict[int, _Run]) -> None:
        self._runs = runs

    def ready_run(self, telegram_id: int):
        return self._runs.get(telegram_id)


def test_fold_treats_case_and_yo_as_same() -> None:
    assert fold_search("Ёлка") == fold_search("елка")
    assert "елка" in fold_search("зелёная ЁЛКА")
    assert like_needle("100%") == "%100\\%%"


def test_snippet_keeps_the_match() -> None:
    text = "начало " + ("слово " * 20) + "нужная елка в середине " + ("хвост " * 20)
    piece = snippet_of(text, "ёлка")
    assert "елка" in fold_search(piece)


@pytest.mark.asyncio
async def test_search_is_scoped_to_the_requesting_account(tmp_path) -> None:
    index = _Index()
    await index.remember_search_messages(
        1,
        [{"chat_id": 100, "message_id": 1, "sent_ms": 10, "text": "секрет Анны"}],
    )
    await index.remember_search_messages(
        2,
        [{"chat_id": 200, "message_id": 2, "sent_ms": 11, "text": "секрет Бориса"}],
    )
    service = MiniAppService(
        index,
        _Manager({5: _Run(1), 8: _Run(2)}),
        None,
        _Hub(),
        MediaCache(str(tmp_path)),
    )
    own = await service.search_messages(5, "секрет")
    other = await service.search_messages(8, "секрет")
    assert [hit["text"] for hit in own["hits"]] == ["секрет Анны"]
    assert [hit["text"] for hit in other["hits"]] == ["секрет Бориса"]
    assert own["total"] == 1
    assert other["total"] == 1


@pytest.mark.asyncio
async def test_search_paginates_newest_first(tmp_path) -> None:
    index = _Index()
    await index.remember_search_messages(
        1,
        [
            {"chat_id": 100, "message_id": 1, "sent_ms": 10, "text": "ёлка раз"},
            {"chat_id": 100, "message_id": 2, "sent_ms": 20, "text": "елка два"},
            {"chat_id": 100, "message_id": 3, "sent_ms": 30, "text": "ЕЛКА три"},
        ],
    )
    service = MiniAppService(
        index,
        _Manager({5: _Run(1)}),
        None,
        _Hub(),
        MediaCache(str(tmp_path)),
    )
    first = await service.search_messages(5, "елка", chat_id=100, limit=2)
    assert [hit["messageId"] for hit in first["hits"]] == ["3", "2"]
    assert first["total"] == 3
    assert first["hasMore"] is True
    second = await service.search_messages(
        5,
        "елка",
        chat_id=100,
        before_ms=20,
        before_id=2,
        limit=2,
    )
    assert [hit["messageId"] for hit in second["hits"]] == ["1"]
    assert second["hasMore"] is False


@pytest.mark.asyncio
async def test_empty_query_is_rejected(tmp_path) -> None:
    service = MiniAppService(
        _Index(),
        _Manager({5: _Run(1)}),
        None,
        _Hub(),
        MediaCache(str(tmp_path)),
    )
    with pytest.raises(WebAppError) as error:
        await service.search_messages(5, "   ")
    assert error.value.status == 400
