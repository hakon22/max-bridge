"""Переподключение MAX: ожидание сессии, лимит параллельных запросов, повтор invoke."""

import asyncio
import time
from typing import Any

from app.logging import log

_MAX_WAIT_SECONDS = 5.0
_WAIT_STEP_SECONDS = 0.15
_TAG = "MaxResilience"
_INSTALLED = False


def is_max_disconnect_error(exc: BaseException) -> bool:
    """Ошибка обрыва сокета или запрос до переподключения PyMax.

    Args:
        exc: Исключение запроса.

    Returns:
        True, если имеет смысл подождать reconnect и повторить.
    """
    if isinstance(exc, (ConnectionError, EOFError, OSError, TimeoutError)):
        return True
    if isinstance(exc, asyncio.CancelledError):
        return False
    message = str(exc).lower()
    return "not connected" in message or "connection is not open" in message


def client_connection_ready(client: object) -> bool:
    """Сокет открыт и PyMax помечен как started.

    Args:
        client: Клиент MAX.

    Returns:
        True, если можно слать запросы.
    """
    try:
        app = getattr(client, "_app", None)
    except RuntimeError:
        return False
    if app is None:
        connected = getattr(client, "is_connected", None)
        return connected is not False
    if not getattr(app, "started", False):
        return False
    connection = getattr(app, "connection", None)
    return connection is None or getattr(connection, "is_open", False)


async def wait_max_session(client: object, timeout: float = _MAX_WAIT_SECONDS) -> bool:
    """Ждёт, пока PyMax снова поднимет started и откроет сокет.

    Args:
        client: Клиент аккаунта.
        timeout: Секунды ожидания.

    Returns:
        True, если сессия готова.
    """
    if client_connection_ready(client):
        return True
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        await asyncio.sleep(_WAIT_STEP_SECONDS)
        if client_connection_ready(client):
            return True
    return False


async def run_invoke_resilient(app: object, call) -> Any:
    """Вызывает App.invoke с семафором прогона и одним повтором после обрыва.

    Args:
        app: Экземпляр pymax.app.App.
        call: Нуларная корутина с исходным invoke.

    Returns:
        Ответ API.
    """
    run = getattr(app, "_bridge_run", None)
    sem = getattr(run, "max_request_sem", None) if run is not None else None
    client = getattr(run, "client", None) if run is not None else None

    async def once() -> Any:
        if client is not None and not await wait_max_session(client, _MAX_WAIT_SECONDS):
            raise ConnectionError("MAX session not ready")
        return await call()

    async def guarded() -> Any:
        if sem is None:
            return await once()
        async with sem:
            return await once()

    try:
        return await guarded()
    except Exception as error:
        if not is_max_disconnect_error(error):
            raise
        log.warning(_TAG, "запрос MAX оборвался, жду сессию", error)
        if client is None or not await wait_max_session(client, _MAX_WAIT_SECONDS):
            raise
        return await guarded()


def install_max_resilience() -> None:
    """Оборачивает pymax.app.App.invoke поверх уже установленных патчей."""
    global _INSTALLED
    if _INSTALLED:
        return
    from pymax.app import App

    previous = App.invoke

    async def invoke(self, opcode, payload, *args, **kwargs):
        async def call():
            return await previous(self, opcode, payload, *args, **kwargs)

        return await run_invoke_resilient(self, call)

    App.invoke = invoke  # type: ignore[method-assign]
    _INSTALLED = True
