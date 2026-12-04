"""Публичные HTTPS-сертификаты для исходящих загрузок.

На Windows встроенный набор CA у Python часто не содержит издателя CDN.
Берём комплект certifi и подставляем его в aiohttp и httpx, если вызывающий
код сам контекст не передал.
"""

import ssl

import aiohttp
import certifi

_INSTALLED = False


def public_ssl_context() -> ssl.SSLContext:
    """Контекст, который доверяет публичным CA из certifi.

    Returns:
        Новый контекст. Его можно отдавать в TCPConnector.
    """
    return ssl.create_default_context(cafile=certifi.where())


def install_public_ca() -> None:
    """Подставляет certifi в новые клиенты aiohttp и httpx.

    Повторный вызов ничего не меняет. Явный ssl или verify у запроса остаётся.
    """
    global _INSTALLED
    if _INSTALLED:
        return
    _INSTALLED = True
    context = public_ssl_context()
    original_connector = aiohttp.TCPConnector.__init__

    def connector_init(self, *args, **kwargs):
        """Ставит certifi, если коннектор создали без своего ssl.

        Args:
            args: Позиционные аргументы TCPConnector.
            kwargs: Именованные. Ключ ssl не затирается.
        """
        kwargs.setdefault("ssl", context)
        original_connector(self, *args, **kwargs)

    aiohttp.TCPConnector.__init__ = connector_init
    _patch_httpx()


def _patch_httpx() -> None:
    """Меняет verify=True у httpx на файл certifi.

    Пакет может быть не установлен: он нужен тестам, не бою.
    """
    try:
        import httpx
    except ImportError:
        return
    bundle = certifi.where()

    def wrap(original):
        """Возвращает конструктор, который подменяет verify=True.

        Args:
            original: Исходный Client.__init__ или AsyncClient.__init__.

        Returns:
            Обёртка с той же сигнатурой.
        """

        def init(self, *args, **kwargs):
            if kwargs.get("verify", True) is True:
                kwargs["verify"] = bundle
            original(self, *args, **kwargs)

        return init

    httpx.Client.__init__ = wrap(httpx.Client.__init__)
    httpx.AsyncClient.__init__ = wrap(httpx.AsyncClient.__init__)
