"""HTTP входа MAX из Mini App."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.max_runtime.manager import LinkStart
from app.webapp.link_service import WebAppLinkService
from tests.test_webapp_api import _settings, _signed, _validate_at_fixed_time


class Members:
    """Белый список и пользователь."""

    def __init__(self, telegram_id: int) -> None:
        self._telegram_id = telegram_id

    async def is_active_member(self, telegram_id: int) -> bool:
        return telegram_id == self._telegram_id

    async def get_user_by_telegram_id(self, telegram_id: int):
        if telegram_id != self._telegram_id:
            return None
        return SimpleNamespace(id=1)

    async def get_max_account_by_user_id(self, user_id: int):
        del user_id
        return None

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
    from app.webapp.link_tracker import LinkAuthTracker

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
