"""Сокеты Mini App. Событие уходит только тому Telegram, чей это аккаунт MAX."""

import asyncio
from collections import defaultdict

from starlette.websockets import WebSocket


class Hub:
    """Держит открытые сокеты и рассылает им JSON."""

    def __init__(self) -> None:
        """Пустой набор соединений."""
        self._sockets: dict[int, set[WebSocket]] = defaultdict(set)
        self._lock = asyncio.Lock()

    async def add(self, telegram_id: int, socket: WebSocket) -> None:
        """Запоминает сокет человека.

        Args:
            telegram_id: Кому принадлежит соединение.
            socket: Уже принятый websocket.
        """
        async with self._lock:
            self._sockets[telegram_id].add(socket)

    async def discard(self, telegram_id: int, socket: WebSocket) -> None:
        """Забывает сокет. Повторный вызов ничего не ломает.

        Args:
            telegram_id: Владелец.
            socket: Закрывающееся соединение.
        """
        async with self._lock:
            self._sockets[telegram_id].discard(socket)
            if not self._sockets[telegram_id]:
                self._sockets.pop(telegram_id, None)

    async def publish(self, telegram_id: int, payload: dict) -> None:
        """Шлёт событие во все открытые Mini App этого человека.

        Чужому telegram_id событие не уходит: набор разделён по id.

        Args:
            telegram_id: Получатель.
            payload: JSON-событие.
        """
        async with self._lock:
            targets = list(self._sockets.get(telegram_id, ()))
        dead: list[WebSocket] = []
        for socket in targets:
            try:
                await socket.send_json(payload)
            except Exception:
                dead.append(socket)
        if not dead:
            return
        async with self._lock:
            live = self._sockets.get(telegram_id)
            if live is None:
                return
            for socket in dead:
                live.discard(socket)
            if not live:
                self._sockets.pop(telegram_id, None)
