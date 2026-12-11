"""HTTP входа MAX из Mini App."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, call

import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient

from app.main import create_app
from app.max_runtime.manager import AccountRun, LinkStart, MaxManager
from app.media_cache import MediaCache
from app.models import MaxAccountStatus
from app.webapp.link_service import WebAppLinkService
from app.webapp.link_tracker import LinkAuthTracker
from app.webapp.service import MiniAppService
from tests.test_webapp_api import _settings, _signed, _validate_at_fixed_time


class Members:
    """Белый список и пользователь."""

    def __init__(self, telegram_id: int) -> None:
        self._telegram_id = telegram_id
        self.account = None

    async def is_active_member(self, telegram_id: int) -> bool:
        return telegram_id == self._telegram_id

    async def get_user_by_telegram_id(self, telegram_id: int):
        if telegram_id != self._telegram_id:
            return None
        return SimpleNamespace(id=1)

    async def get_max_account_by_user_id(self, user_id: int):
        del user_id
        return self.account

    async def activate_max_account(self, account_id: int, max_user_id, display_name) -> None:
        self.account = SimpleNamespace(id=account_id, status=MaxAccountStatus.ACTIVE)

    async def save_profile(self, *args, **kwargs) -> None:
        return None

    async def take_pending_invite(self, username_lower: str):  # noqa: ARG002
        return None

    async def allow_user(self, telegram_id: int):  # noqa: ARG002
        return None


class FakeManager:
    """Подмена MaxManager для маршрутов входа."""

    def __init__(self) -> None:
        self.codes: list[str] = []
        self.phones: list[str] = []

    async def begin_link(self, telegram_id: int, user_id: int, phone: str) -> LinkStart:
        del telegram_id, user_id
        self.phones.append(phone)
        return LinkStart(True)

    def pending_link(self, telegram_id: int):
        del telegram_id
        if not self.phones:
            return None
        provider = SimpleNamespace(code_requested=SimpleNamespace(is_set=lambda: True))
        return SimpleNamespace(
            phone="+79991234567",
            sms_meta=SimpleNamespace(code_length=6, resend_seconds=60),
            code_provider=provider,
        )

    def submit_code(self, telegram_id: int, code: str) -> bool:
        del telegram_id
        self.codes.append(code)
        return True

    def submit_password(self, telegram_id: int, password: str) -> bool:
        del telegram_id, password
        return True

    async def cancel_link(self, telegram_id: int) -> None:
        del telegram_id

    async def unlink(self, user_id: int) -> bool:
        del user_id
        return True


@pytest.fixture
def link_client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("app.webapp.auth.validate_init_data", _validate_at_fixed_time)
    app = create_app(_settings(), start_runtime=False)
    repository = Members(77)
    manager = FakeManager()
    tracker = LinkAuthTracker()
    app.state.repository = repository
    app.state.link = WebAppLinkService(repository, manager, tracker)
    app.state.webapp = SimpleNamespace()
    return app, manager, tracker


def test_auth_status_unlinked(link_client) -> None:
    app, _, _ = link_client
    with TestClient(app) as client:
        response = client.get(
            "/api/auth/max/status",
            headers={"X-Telegram-Init-Data": _signed(77)},
        )
    assert response.status_code == 200
    body = response.json()
    assert body["linked"] is False
    assert body["step"] == "IDLE"


async def test_chat_list_reports_startup_while_history_is_imported(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("app.webapp.auth.validate_init_data", _validate_at_fixed_time)
    settings = _settings()
    app = create_app(settings, start_runtime=False)
    repository = Members(77)
    tracker = LinkAuthTracker()
    importing = asyncio.Event()
    finish_import = asyncio.Event()

    async def catch_up(*args) -> None:
        importing.set()
        await finish_import.wait()

    bridge = SimpleNamespace(catch_up=catch_up)
    manager = MaxManager(repository, settings, bridge, None, tracker)
    run = AccountRun(
        account_id=1,
        user_id=1,
        telegram_id=77,
        phone="+79991234567",
        client=SimpleNamespace(me=None),
        task=None,
        lock=asyncio.Lock(),
        ready=asyncio.Event(),
        announce_link=False,
        code_provider=None,
        password_provider=None,
    )
    manager._runs[run.account_id] = run
    app.state.repository = repository
    app.state.link = WebAppLinkService(repository, manager, tracker)
    app.state.webapp = MiniAppService(repository, manager, bridge, None, MediaCache(str(tmp_path)))
    headers = {"X-Telegram-Init-Data": _signed(77)}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        starting = asyncio.create_task(manager._on_started(run, run.client))
        try:
            await asyncio.wait_for(importing.wait(), timeout=1)
            status = await client.get("/api/auth/max/status", headers=headers)
            assert status.json()["linked"] is True
            pending = await client.get("/api/chats?fresh=1", headers=headers)
            assert pending.status_code == 503
            assert pending.json() == {"detail": "max_starting"}
        finally:
            finish_import.set()
            await starting

        ready = await client.get("/api/chats?fresh=1", headers=headers)
        assert ready.status_code == 200
        assert ready.json()["chats"] == []


@pytest.mark.parametrize("first_delivery_fails", [False, True])
async def test_link_confirmation_retries_only_after_failed_delivery(
    first_delivery_fails: bool,
) -> None:
    repository = SimpleNamespace(
        activate_max_account=AsyncMock(),
        get_user_by_id=AsyncMock(return_value=SimpleNamespace(forum_chat_id=None)),
    )
    bridge = SimpleNamespace(catch_up=AsyncMock())
    events = SimpleNamespace(link_succeeded=AsyncMock())
    if first_delivery_fails:
        events.link_succeeded.side_effect = [OSError("Telegram недоступен"), None]
    manager = MaxManager(repository, _settings(), bridge, None, events)
    run = AccountRun(
        account_id=1,
        user_id=1,
        telegram_id=77,
        phone="+79991234567",
        client=SimpleNamespace(me=None),
        task=None,
        lock=asyncio.Lock(),
        ready=asyncio.Event(),
        announce_link=True,
        code_provider=None,
        password_provider=None,
    )

    await manager._on_started(run, run.client)
    assert run.announce_link is first_delivery_fails

    await manager._on_started(run, run.client)
    assert run.announce_link is False
    expected_attempts = 2 if first_delivery_fails else 1
    notification = call(run.telegram_id, run.phone, False)
    assert events.link_succeeded.await_args_list == [notification] * expected_attempts
    assert bridge.catch_up.await_count == 2
    assert repository.activate_max_account.await_count == 2


def test_start_and_submit_code(link_client) -> None:
    app, manager, _ = link_client
    headers = {"X-Telegram-Init-Data": _signed(77)}
    with TestClient(app) as client:
        start = client.post(
            "/api/auth/max/start",
            headers=headers,
            json={"phone": "+7 999 123-45-67"},
        )
        assert start.status_code == 200
        assert start.json()["step"] == "CODE"
        assert manager.phones == ["+79991234567"]
        code = client.post(
            "/api/auth/max/code",
            headers=headers,
            json={"code": "123456"},
        )
        assert code.status_code == 200
        assert manager.codes == ["123456"]


def test_start_rejects_bad_phone(link_client) -> None:
    app, _, _ = link_client
    with TestClient(app) as client:
        response = client.post(
            "/api/auth/max/start",
            headers={"X-Telegram-Init-Data": _signed(77)},
            json={"phone": "abc"},
        )
    assert response.status_code == 400
    assert response.json()["detail"] == "phone"


def test_auth_requires_signature(link_client) -> None:
    app, _, _ = link_client
    with TestClient(app) as client:
        response = client.get("/api/auth/max/status")
    assert response.status_code == 401
