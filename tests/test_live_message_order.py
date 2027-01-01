"""Порядок live-сообщений при параллельных обработчиках PyMax."""

import asyncio
from types import SimpleNamespace

import pytest

from app.webapp.service import MiniAppService


@pytest.mark.asyncio
async def test_concurrent_live_messages_keep_forum_and_socket_order() -> None:
    """Медленная гидратация первого сообщения не должна опережать второе."""
    run_ready = asyncio.Event()
    run_ready.set()

    class Client:
        contacts: list = []
        chats: list = []
        me = SimpleNamespace(contact=SimpleNamespace(id=1))

    forum_order: list[int] = []
    socket_order: list[int] = []

    class Bridge:
        async def forward_max_message(
            self,
            account_id: int,
            client: object,
            message: object,
        ) -> bool:
            del account_id, client
            forum_order.append(int(message.id))
            return True

    class Hub:
        async def publish(self, telegram_id: int, payload: dict) -> None:
            del telegram_id
            socket_order.append(int(payload["message"]["id"]))

    service = MiniAppService(None, None, Bridge(), Hub(), None)
    run = SimpleNamespace(
        telegram_id=1,
        account_id=1,
        lock=asyncio.Lock(),
        alive=True,
        ready=run_ready,
    )
    original_prepare = service.prepare_live_message

    async def slow_prepare(run_obj: object, client: object, message: object) -> None:
        if getattr(message, "id", None) == 1:
            await asyncio.sleep(0.2)
        await original_prepare(run_obj, client, message)

    service.prepare_live_message = slow_prepare  # type: ignore[method-assign]

    def make_message(message_id: int) -> SimpleNamespace:
        return SimpleNamespace(
            id=message_id,
            chat_id=9,
            time=message_id,
            sender=8,
            text=f"m{message_id}",
            attaches=[],
            link=None,
            status=None,
        )

    bridge = Bridge()

    async def forward_under_lock(message: object) -> None:
        await run.ready.wait()
        if not run.alive:
            return
        async with run.lock:
            await bridge.forward_max_message(1, Client(), message)
            await service.on_message(run, Client(), message)

    first = asyncio.create_task(forward_under_lock(make_message(1)))
    await asyncio.sleep(0.02)
    second = asyncio.create_task(forward_under_lock(make_message(2)))
    await asyncio.gather(first, second)

    assert forum_order == [1, 2]
    assert socket_order == [1, 2]
