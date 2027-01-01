"""Переподключение MAX и повтор запросов после обрыва сокета."""

import asyncio
from types import SimpleNamespace

import pytest

from app.max_runtime.max_resilience import (
    is_max_disconnect_error,
    run_invoke_resilient,
    wait_max_session,
)


def test_disconnect_error_matches_not_connected() -> None:
    assert is_max_disconnect_error(ConnectionError("Not connected to the server"))


@pytest.mark.asyncio
async def test_wait_max_session_returns_when_client_reopens() -> None:
    state = {"ready": False}

    class Client:
        @property
        def _app(self) -> object:
            return SimpleNamespace(
                started=state["ready"],
                connection=SimpleNamespace(is_open=state["ready"]),
            )

    async def flip() -> None:
        await asyncio.sleep(0.05)
        state["ready"] = True

    asyncio.create_task(flip())
    assert await wait_max_session(Client(), timeout=1.0) is True


@pytest.mark.asyncio
async def test_invoke_retries_once_after_disconnect() -> None:
    calls = {"count": 0}
    client = SimpleNamespace(
        _app=SimpleNamespace(
            started=True,
            connection=SimpleNamespace(is_open=True),
        ),
    )
    run = SimpleNamespace(client=client, max_request_sem=asyncio.Semaphore(4))
    app = SimpleNamespace(_bridge_run=run)

    async def call() -> str:
        calls["count"] += 1
        if calls["count"] == 1:
            client._app.connection.is_open = False
            client._app.started = False

            async def heal() -> None:
                await asyncio.sleep(0.05)
                client._app.started = True
                client._app.connection.is_open = True

            asyncio.create_task(heal())
            raise ConnectionError("Not connected to the server")
        return "ok"

    assert await run_invoke_resilient(app, call) == "ok"
    assert calls["count"] == 2
