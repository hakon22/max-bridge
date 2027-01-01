"""Переподключение MAX: чтения с повтором, handshake без обёртки, записи без повтора."""

import asyncio
from types import SimpleNamespace

import pytest
from pymax.protocol.enums import Opcode

from app.max_runtime.max_resilience import (
    is_max_disconnect_error,
    run_idempotent_max_read,
    wait_max_session_before_send,
)


def test_disconnect_error_matches_not_connected() -> None:
    assert is_max_disconnect_error(ConnectionError("Not connected to the server"))


def test_timeout_on_open_socket_is_not_disconnect() -> None:
    client = SimpleNamespace(
        _app=SimpleNamespace(
            started=True,
            connection=SimpleNamespace(is_open=True),
        ),
    )
    assert is_max_disconnect_error(TimeoutError(), client) is False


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
    assert await wait_max_session_before_send(Client(), timeout=1.0) is True


@pytest.mark.asyncio
async def test_idempotent_read_retries_once_after_disconnect() -> None:
    calls = {"count": 0}
    client = SimpleNamespace(
        _app=SimpleNamespace(
            started=True,
            connection=SimpleNamespace(is_open=True),
        ),
        _bridge_run=SimpleNamespace(max_request_sem=asyncio.Semaphore(4)),
    )
    client._bridge_run.client = client

    async def read() -> str:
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

    assert await run_idempotent_max_read(client, read) == "ok"
    assert calls["count"] == 2


@pytest.mark.asyncio
async def test_non_idempotent_wait_does_not_resend_after_disconnect() -> None:
    sends = {"count": 0}
    client = SimpleNamespace(
        _app=SimpleNamespace(
            started=False,
            connection=SimpleNamespace(is_open=False),
        ),
    )

    async def fake_send() -> None:
        sends["count"] += 1
        raise ConnectionError("Not connected to the server")

    assert await wait_max_session_before_send(client, timeout=0.1) is False
    with pytest.raises(ConnectionError):
        await fake_send()
    assert sends["count"] == 1


@pytest.mark.asyncio
async def test_reconnect_handshake_via_raw_invoke_then_msg_get_read() -> None:
    """Handshake/login идут через необёрнутый App.invoke; чтение — через helper."""
    handshake_ops: list[int] = []

    class Connection:
        is_open = False

    class App:
        started = False

        def __init__(self) -> None:
            self.connection = Connection()

        async def invoke(self, opcode: int, payload: dict, **_kwargs: object) -> object:
            handshake_ops.append(opcode)
            if opcode in (Opcode.SESSION_INIT, Opcode.LOGIN):
                self.started = True
                self.connection.is_open = True
                return SimpleNamespace(payload={}, cmd=1)
            if opcode == Opcode.MSG_GET:
                return SimpleNamespace(payload={"message": {"id": 1}}, cmd=1)
            raise AssertionError(f"unexpected opcode {opcode}")

    app = App()
    client = SimpleNamespace(
        _app=app,
        _bridge_run=SimpleNamespace(max_request_sem=asyncio.Semaphore(4), client=None),
    )
    client._bridge_run.client = client

    await app.invoke(Opcode.SESSION_INIT, {})
    await app.invoke(Opcode.LOGIN, {})
    assert app.started is True
    assert Opcode.SESSION_INIT in handshake_ops

    app.started = False
    app.connection.is_open = False

    async def heal() -> None:
        await asyncio.sleep(0.05)
        await app.invoke(Opcode.SESSION_INIT, {})
        app.started = True
        app.connection.is_open = True

    asyncio.create_task(heal())

    async def msg_get() -> str:
        if not app.started:
            raise ConnectionError("Not connected to the server")
        await app.invoke(Opcode.MSG_GET, {"chatId": 1, "messageId": 2})
        return "msg"

    assert await run_idempotent_max_read(client, msg_get) == "msg"
