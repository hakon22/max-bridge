"""Несколько получателей событий входа MAX."""

from typing import Protocol


class LoginEventsLike(Protocol):
    """Минимальный набор колбэков MaxManager."""

    async def password_required(self, telegram_id: int, hint: str | None) -> None: ...

    async def link_succeeded(self, telegram_id: int, phone: str, forum_bound: bool) -> None: ...

    async def link_failed(self, telegram_id: int) -> None: ...

    async def code_wait_expired(self, telegram_id: int) -> None: ...

    async def two_factor_required(self, telegram_id: int) -> None: ...

    async def history_import_started(self, telegram_id: int) -> None: ...

    async def history_import_finished(self, telegram_id: int) -> None: ...

    async def session_lost(self, telegram_id: int) -> None: ...


class CompositeLoginEvents:
    """Зовёт несколько обработчиков входа: бот, Mini App и прочее."""

    def __init__(self, *delegates: LoginEventsLike) -> None:
        """Запоминает список делегатов.

        Args:
            delegates: Объекты с методами LoginEvents.
        """
        self._delegates = delegates

    async def password_required(self, telegram_id: int, hint: str | None) -> None:
        """MAX попросил пароль 2FA.

        Args:
            telegram_id: Кому писать.
            hint: Подсказка MAX.
        """
        await self._fan("password_required", telegram_id, hint)

    async def link_succeeded(self, telegram_id: int, phone: str, forum_bound: bool) -> None:
        """Вход прошёл.

        Args:
            telegram_id: Кому.
            phone: Номер.
            forum_bound: Есть ли форум.
        """
        await self._fan("link_succeeded", telegram_id, phone, forum_bound)

    async def link_failed(self, telegram_id: int) -> None:
        """Код или пароль не подошли.

        Args:
            telegram_id: Кому.
        """
        await self._fan("link_failed", telegram_id)

    async def code_wait_expired(self, telegram_id: int) -> None:
        """Код или пароль не прислали вовремя.

        Args:
            telegram_id: Кому.
        """
        await self._fan("code_wait_expired", telegram_id)

    async def two_factor_required(self, telegram_id: int) -> None:
        """MAX не пускает без пароля в официальном приложении.

        Args:
            telegram_id: Кому.
        """
        await self._fan("two_factor_required", telegram_id)

    async def history_import_started(self, telegram_id: int) -> None:
        """Импорт истории начался.

        Args:
            telegram_id: Кому.
        """
        await self._fan("history_import_started", telegram_id)

    async def history_import_finished(self, telegram_id: int) -> None:
        """Импорт истории закончился.

        Args:
            telegram_id: Кому.
        """
        await self._fan("history_import_finished", telegram_id)

    async def session_lost(self, telegram_id: int) -> None:
        """Сессия оборвалась.

        Args:
            telegram_id: Кому.
        """
        await self._fan("session_lost", telegram_id)

    async def _fan(self, name: str, *args: object) -> None:
        """Вызывает одинаковый метод у всех делегатов.

        Args:
            name: Имя метода.
            args: Аргументы.
        """
        for delegate in self._delegates:
            method = getattr(delegate, name, None)
            if method is None:
                continue
            await method(*args)
