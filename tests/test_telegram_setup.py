import pytest

from app.config import Settings, SettingsError
from app.main import serve_with_reload
from app.telegram_session import TelegramHttpSession, _attach_proxy
from app.telegram_setup import (
    TelegramReceiveMode,
    http_bind_host,
    prepare_telegram_startup,
    proxy_url,
)


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": "postgresql://localhost/max_bridge",
        "telegram_admin_id": 900001,
        "environment": "development",
        "_env_file": None,
    }
    values.update(overrides)
    return Settings(**values)


def test_development_reloads_and_production_does_not() -> None:
    assert serve_with_reload(_settings()) is True
    assert serve_with_reload(_settings(environment="production")) is False


def test_development_polls_even_when_webhook_url_is_set() -> None:
    startup = prepare_telegram_startup(
        _settings(
            telegram_webhook_url="https://max.am-projects.ru/api/telegram/webhook",
            telegram_webhook_secret="",
        )
    )
    assert startup.mode == TelegramReceiveMode.POLLING
    assert startup.webhook_url == ""
    assert startup.webhook_secret == ""


def test_production_requires_webhook_url_and_secret() -> None:
    with pytest.raises(SettingsError, match="TELEGRAM_WEBHOOK_URL"):
        prepare_telegram_startup(_settings(environment="production"))
    with pytest.raises(SettingsError, match="TELEGRAM_WEBHOOK_SECRET"):
        prepare_telegram_startup(
            _settings(
                environment="production",
                telegram_webhook_url="https://max.am-projects.ru/api/telegram/webhook",
            )
        )


def test_production_webhook_keeps_the_secret() -> None:
    startup = prepare_telegram_startup(
        _settings(
            environment="production",
            telegram_webhook_url=" https://max.am-projects.ru/api/telegram/webhook ",
            telegram_webhook_secret=" secret ",
        )
    )
    assert startup.mode == TelegramReceiveMode.WEBHOOK
    assert startup.webhook_url == "https://max.am-projects.ru/api/telegram/webhook"
    assert startup.webhook_secret == "secret"


def test_proxy_turns_on_only_when_all_three_parts_are_set() -> None:
    assert proxy_url("", "", "") is None
    assert proxy_url("user", "", "proxy.example:443") is None
    assert proxy_url("user", "pass", "") is None
    url = proxy_url("user", "p@ss:word", "proxy.example:443")
    assert url == "https://user:p%40ss%3Aword@proxy.example:443"


async def test_proxy_is_attached_to_every_request() -> None:
    class Client:
        """Подмена aiohttp, чтобы увидеть аргументы запроса."""

        def __init__(self) -> None:
            self.seen: dict[str, object] = {}

        async def _request(self, method: str, url: str, **kwargs: object) -> str:
            """Запоминает kwargs.

            Args:
                method: Метод.
                url: Адрес.
                kwargs: Аргументы.

            Returns:
                Короткая метка.
            """
            del method, url
            self.seen = kwargs
            return "sent"

    client = Client()
    _attach_proxy(client, "https://user:pass@127.0.0.1:8443")
    result = await client._request("GET", "https://api.telegram.org/bot")
    assert result == "sent"
    assert client.seen["proxy"] == "https://user:pass@127.0.0.1:8443"

    session = TelegramHttpSession("https://user:pass@127.0.0.1:8443")
    client = await session.create_session()
    try:
        assert client._max_bridge_proxy_ready is True
    finally:
        await session.close()


def test_proxy_from_settings_reaches_startup() -> None:
    startup = prepare_telegram_startup(
        _settings(proxy_user="user", proxy_pass="pass", proxy_host="proxy.example:443")
    )
    assert startup.mode == TelegramReceiveMode.POLLING
    assert startup.proxy_url == "https://user:pass@proxy.example:443"


def test_bind_host_follows_development_setting() -> None:
    assert http_bind_host(_settings(dev_bind_host="127.0.0.1")) == "127.0.0.1"
    production = _settings(environment="production", dev_bind_host="127.0.0.1")
    assert http_bind_host(production) == "0.0.0.0"
