"""Ожидание сессии MAX и безопасный повтор только для идемпотентных чтений."""

import asyncio
import time
from typing import TypeVar

from app.logging import log

_MAX_WAIT_SECONDS = 5.0
_SEND_WAIT_SECONDS = 30.0
_WAIT_STEP_SECONDS = 0.15
_TAG = "MaxResilience"
_T = TypeVar("_T")


def is_max_disconnect_error(exc: BaseException, client: object | None = None) -> bool:
    """Ошибка обрыва сокета; не путать с таймаутом на живом соединении.

    Args:
        exc: Исключение запроса.
        client: Клиент для проверки, открыт ли сокет при TimeoutError.

    Returns:
        True, если имеет смысл подождать reconnect и повторить чтение.
    """
    if isinstance(exc, asyncio.CancelledError):
        return False
    if isinstance(exc, TimeoutError):
        return False
    if isinstance(exc, (ConnectionError, EOFError)):
        return True
    if isinstance(exc, OSError) and (client is None or not client_connection_ready(client)):
        return True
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


async def wait_max_session_before_send(
    client: object,
    timeout: float = _SEND_WAIT_SECONDS,
) -> bool:
    """Перед отправкой или реакцией — только ждать сессию, без повтора.

    Args:
        client: Клиент MAX.
        timeout: Секунды ожидания. Для отправки по умолчанию около 30 с.

    Returns:
        True, если сокет готов принять запрос.
    """
    return await wait_max_session(client, timeout)


def _request_sem(client: object) -> asyncio.Semaphore | None:
    run = getattr(client, "_bridge_run", None)
    if run is None:
        return None
    return getattr(run, "max_request_sem", None)


async def run_idempotent_max_read(client: object, factory) -> _T:
    """Чтение с лимитом параллелизма и одним повтором после обрыва.

    Не использовать для MSG_SEND, реакций и других записей.

    Args:
        client: Клиент аккаунта.
        factory: Нуларная корутина (get_message, fetch_history, …).

    Returns:
        Результат factory.
    """

    async def attempt() -> _T:
        if not await wait_max_session(client, _MAX_WAIT_SECONDS):
            raise ConnectionError("MAX session not ready")
        sem = _request_sem(client)
        if sem is None:
            return await factory()
        async with sem:
            return await factory()

    try:
        return await attempt()
    except Exception as error:
        if not is_max_disconnect_error(error, client):
            raise
        log.warning(_TAG, "чтение MAX оборвалось, жду сессию", error)
        if not await wait_max_session(client, _MAX_WAIT_SECONDS):
            raise
        return await attempt()
