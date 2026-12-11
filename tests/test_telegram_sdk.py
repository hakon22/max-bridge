import asyncio
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.webapp import telegram_sdk

SDK_PATH = "/api/telegram/webapp/telegram-web-app.js"
SDK_PREVIOUS = b"window.Telegram.WebApp = { initData: '', version: '8.0' };"
SDK_UPDATED = b"window.Telegram.WebApp = { initData: '', version: '9.0' };"


def _settings(cache_dir: Path) -> Settings:
    return Settings(
        _env_file=None,
        database_url="postgresql://localhost/max_bridge",
        telegram_admin_id=5,
        telegram_bot_token="",
        telegram_sdk_cache_dir=cache_dir,
        proxy_user="test-user",
        proxy_pass="test-password",
        proxy_host="proxy.example:8443",
    )


def test_sdk_serves_bundled_copy_and_revalidates_browser_cache(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path), start_runtime=False)
    with TestClient(app) as client:
        response = client.get(SDK_PATH)
        etag = response.headers["etag"]
        not_modified = client.get(SDK_PATH, headers={"If-None-Match": f'"old", W/{etag}'})
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/javascript; charset=utf-8"
    assert response.headers["cache-control"] == "no-cache"
    assert b"window.Telegram.WebApp" in response.content
    assert etag == f'"{sha256(response.content).hexdigest()}"'
    assert not_modified.status_code == 304
    assert not_modified.content == b""
    assert not_modified.headers["etag"] == etag


async def test_sdk_refreshes_once_through_proxy_while_api_serves_saved_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache_path = tmp_path / telegram_sdk.SDK_FILENAME
    cache_path.write_bytes(SDK_PREVIOUS)
    app = create_app(_settings(tmp_path))
    monkeypatch.setattr("app.main.configure_logging", lambda settings: None)
    monkeypatch.setattr("app.main.warn_missing_ffmpeg", lambda settings: None)
    monkeypatch.setattr(
        "app.main.create_engine", lambda settings: SimpleNamespace(dispose=AsyncMock())
    )
    monkeypatch.setattr("app.main.create_session_factory", lambda engine: None)
    monkeypatch.setattr("app.main.upgrade_database_async", AsyncMock())
    monkeypatch.setattr(
        "app.main.Repository", lambda factory: SimpleNamespace(ensure_admin=AsyncMock())
    )
    download_started = asyncio.Event()
    allow_download = asyncio.Event()
    refresh_finished = asyncio.Event()
    sdk = app.state.telegram_sdk
    refresh = sdk.refresh

    async def download_chunks(chunk_size: int):
        download_started.set()
        await allow_download.wait()
        yield SDK_UPDATED

    async def track_refresh(proxy: str) -> None:
        await refresh(proxy)
        refresh_finished.set()

    monkeypatch.setattr(sdk, "refresh", track_refresh)
    session = MagicMock()
    session.get.return_value.__aenter__.return_value = SimpleNamespace(
        status=200,
        content_type="application/javascript",
        content=SimpleNamespace(iter_chunked=download_chunks),
    )
    session_factory = MagicMock()
    session_factory.return_value.__aenter__.return_value = session
    monkeypatch.setattr(telegram_sdk.aiohttp, "ClientSession", session_factory)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        await asyncio.wait_for(download_started.wait(), timeout=3)
        previous = await client.get(SDK_PATH)
        assert previous.content == SDK_PREVIOUS
        allow_download.set()
        await asyncio.wait_for(refresh_finished.wait(), timeout=3)
        updated = await client.get(SDK_PATH, headers={"If-None-Match": previous.headers["etag"]})
        assert updated.status_code == 200
        assert updated.content == SDK_UPDATED
        assert updated.headers["etag"] != previous.headers["etag"]

    assert cache_path.read_bytes() == SDK_UPDATED
    session.get.assert_called_once_with(
        telegram_sdk.SDK_URL,
        proxy="https://test-user:test-password@proxy.example:8443",
        allow_redirects=False,
    )


@pytest.mark.parametrize("download_result", [TimeoutError(), b"<html>Proxy error</html>"])
async def test_failed_sdk_refresh_keeps_last_good_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, download_result: Exception | bytes
) -> None:
    cache_path = tmp_path / telegram_sdk.SDK_FILENAME
    cache_path.write_bytes(SDK_PREVIOUS)
    sdk = telegram_sdk.TelegramWebAppScript(tmp_path)
    sdk.load_cached()
    download = (
        AsyncMock(side_effect=download_result)
        if isinstance(download_result, Exception)
        else AsyncMock(return_value=download_result)
    )
    monkeypatch.setattr(telegram_sdk, "_download_sdk", download)

    await sdk.refresh("https://proxy.example")

    assert sdk.asset.content == SDK_PREVIOUS
    assert cache_path.read_bytes() == SDK_PREVIOUS


async def test_invalid_cached_sdk_falls_back_to_bundle_without_proxy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / telegram_sdk.SDK_FILENAME).write_text("<html>Proxy error</html>", encoding="utf-8")
    sdk = telegram_sdk.TelegramWebAppScript(tmp_path)
    bundled = sdk.asset
    download = AsyncMock()
    monkeypatch.setattr(telegram_sdk, "_download_sdk", download)

    sdk.load_cached()
    await sdk.refresh(None)

    assert sdk.asset is bundled
    download.assert_not_called()


async def test_sdk_keeps_previous_file_if_replacement_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache_path = tmp_path / telegram_sdk.SDK_FILENAME
    cache_path.write_bytes(SDK_PREVIOUS)
    sdk = telegram_sdk.TelegramWebAppScript(tmp_path)
    sdk.load_cached()

    def deny_replacement(self: Path, target: Path) -> Path:
        raise PermissionError("cache is not writable")

    monkeypatch.setattr(telegram_sdk, "_download_sdk", AsyncMock(return_value=SDK_UPDATED))
    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", deny_replacement)
        await sdk.refresh("https://proxy.example")

    assert sdk.asset.content == SDK_PREVIOUS
    assert cache_path.read_bytes() == SDK_PREVIOUS
    assert list(tmp_path.iterdir()) == [cache_path]
