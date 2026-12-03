"""Откуда PyMax берёт SMS-код и пароль 2FA: из сообщения боту, а не из консоли."""

import asyncio

from app.constants import LOGIN_INPUT_TIMEOUT_SECONDS


class LoginInputTimeout(Exception):
    """Человек не прислал код или пароль вовремя."""


class RefusingCodeProvider:
    """Заглушка для уже сохранённой сессии: сама она код у человека не просит."""

    async def get_code(self, phone: str) -> str:
        """Отказывает, если сессия всё-таки запросила код.

        Args:
            phone: Номер. Не используется.

        Raises:
            RuntimeError: Всегда. Человеку в этом случае нужен /link.
        """
        del phone
        raise RuntimeError("сессия MAX не восстановлена, нужен /link")

    async def get_password(self, hint: str | None = None) -> str:
        """Отказывает, если сессия запросила пароль без участия человека.

        Args:
            hint: Подсказка. Не используется.

        Raises:
            RuntimeError: Всегда.
        """
        del hint
        raise RuntimeError("сессия MAX не восстановлена, нужен /link")


class BotSmsCodeProvider:
    """Ждёт код, который придёт отдельным сообщением."""

    def __init__(self) -> None:
        """Готовит событие «MAX запросил код» и будущий ответ."""
        self.code_requested = asyncio.Event()
        self._future: asyncio.Future[str] | None = None

    async def get_code(self, phone: str) -> str:
        """Вызывается PyMax после того, как SMS запрошена.

        Args:
            phone: Номер, на который ушёл код. В ответе не используется.

        Returns:
            Код из Telegram.

        Raises:
            LoginInputTimeout: Код не пришёл за отведённое время.
        """
        del phone
        loop = asyncio.get_running_loop()
        self._future = loop.create_future()
        self.code_requested.set()
        return await _wait(self._future)

    def submit(self, code: str) -> bool:
        """Отдаёт код ждущему PyMax.

        Args:
            code: Цифры из сообщения.

        Returns:
            False, если код сейчас никто не ждёт.
        """
        return _resolve(self._future, code)


class BotPasswordProvider:
    """Ждёт пароль 2FA. Перед ожиданием зовёт callback, чтобы бот спросил человека."""

    def __init__(self, on_required) -> None:
        """Сохраняет способ спросить пароль.

        Args:
            on_required: async (hint) -> None. Пишет в Telegram и переключает шаг.
        """
        self._on_required = on_required
        self._future: asyncio.Future[str] | None = None

    async def get_password(self, hint: str | None = None) -> str:
        """Спрашивает пароль и ждёт следующее сообщение.

        Args:
            hint: Подсказка от MAX, если она есть.

        Returns:
            Введённый пароль.

        Raises:
            LoginInputTimeout: Пароль не пришёл вовремя.
        """
        loop = asyncio.get_running_loop()
        self._future = loop.create_future()
        await self._on_required(hint)
        return await _wait(self._future)

    def submit(self, password: str) -> bool:
        """Отдаёт пароль ждущему PyMax.

        Args:
            password: Текст сообщения.

        Returns:
            False, если пароль сейчас никто не ждёт.
        """
        return _resolve(self._future, password)


async def _wait(future: asyncio.Future[str]) -> str:
    """Ждёт ответ с таймаутом.

    Args:
        future: Куда submit кладёт текст.

    Returns:
        Введённый текст.

    Raises:
        LoginInputTimeout: Время вышло.
    """
    try:
        return await asyncio.wait_for(future, timeout=LOGIN_INPUT_TIMEOUT_SECONDS)
    except TimeoutError as error:
        raise LoginInputTimeout() from error


def _resolve(future: asyncio.Future[str] | None, value: str) -> bool:
    """Кладёт значение в future, если она ещё жива.

    Args:
        future: Ожидание или None.
        value: Ответ человека.

    Returns:
        True, если PyMax его получит.
    """
    if future is None or future.done():
        return False
    future.set_result(value)
    return True
