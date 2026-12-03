"""Сессия aiogram с тем же HTTPS-прокси, что HttpsProxyAgent в am-projects.

Встроенный аргумент proxy у AiohttpSession понимает только http и socks.
Там схема https:// отвергается. am-projects собирает URL
https://user:pass@host, и aiohttp умеет такой прокси на каждом запросе.
Через эту сессию идут и методы Bot API, и скачивание файлов.
"""

from aiogram.client.session.aiohttp import AiohttpSession
from aiohttp import ClientSession


class TelegramHttpSession(AiohttpSession):
    """AiohttpSession, которая подставляет прокси во все исходящие запросы."""

    def __init__(self, proxy: str) -> None:
        """Запоминает URL прокси.

        Args:
            proxy: https://user:pass@host, уже собранный и без пустых частей.
        """
        super().__init__()
        self._outbound_proxy = proxy

    async def create_session(self) -> ClientSession:
        """Открывает клиент aiohttp и вешает на него прокси.

        Returns:
            Сессия, у которой каждый запрос идёт через self._outbound_proxy.
        """
        session = await super().create_session()
        if getattr(session, "_max_bridge_proxy_ready", False):
            return session
        _attach_proxy(session, self._outbound_proxy)
        return session


def _attach_proxy(session: ClientSession, proxy: str) -> None:
    """Подменяет отправку запроса, чтобы в него попал proxy.

    Args:
        session: Клиент aiohttp.
        proxy: URL прокси.
    """
    original = session._request

    async def send(method: str, url: str, **kwargs: object):
        """Добавляет прокси, если вызывающий код его ещё не передал.

        Args:
            method: HTTP-метод.
            url: Адрес Bot API или файла.
            kwargs: Остальные аргументы aiohttp.

        Returns:
            То, что вернул исходный _request.
        """
        kwargs.setdefault("proxy", proxy)
        return await original(method, url, **kwargs)

    session._request = send
    session._max_bridge_proxy_ready = True
