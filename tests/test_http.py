import hashlib
import hmac
import json
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.api import ClientLogLimiter
from app.config import Settings
from app.init_data import validate_init_data
from app.main import create_app

TOKEN = "123456:TEST_TOKEN"
NOW_MS = 1_700_000_000_000


def _settings() -> Settings:
    return Settings(
        database_url="postgresql://localhost/max_bridge",
        telegram_bot_token=TOKEN,
        telegram_admin_id=5,
        session_encryption_key="",
        init_data_max_age_seconds=1800,
    )


def _signed(user_id: int) -> str:
    pairs = {
        "auth_date": str(NOW_MS // 1000),
        "user": json.dumps({"id": user_id, "first_name": "Ann"}, separators=(",", ":")),
    }
    data_check = "\n".join(f"{key}={pairs[key]}" for key in sorted(pairs))
    secret = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    digest = hmac.new(secret, data_check.encode(), hashlib.sha256).hexdigest()
    return urlencode({**pairs, "hash": digest})


class Members:
    """Подмена белого списка без базы."""

    def __init__(self, allowed: set[int]) -> None:
        self._allowed = allowed

    async def is_active_member(self, telegram_id: int) -> bool:
        return telegram_id in self._allowed

    async def save_profile(self, *args, **kwargs) -> None:
        return None

    async def take_pending_invite(self, username_lower: str):  # noqa: ARG002
        return None

    async def allow_user(self, telegram_id: int):  # noqa: ARG002
        return None


def test_health() -> None:
    app = create_app(_settings(), start_runtime=False)
    with TestClient(app) as client:
        response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_webapp_session_rejects_bad_signature() -> None:
    app = create_app(_settings(), start_runtime=False)
    with TestClient(app) as client:
        response = client.post(
            "/api/telegram/webapp/session",
            json={"init_data": "auth_date=1&user=%7B%7D&hash=dead"},
        )
    assert response.status_code == 401


def test_webapp_session_accepts_a_whitelisted_user(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.api.validate_init_data", _validate_at_fixed_time)
    app = create_app(_settings(), start_runtime=False)
    app.state.repository = Members({77})
    with TestClient(app) as client:
        allowed = client.post(
            "/api/telegram/webapp/session",
            json={"init_data": _signed(77)},
        )
        stranger = client.post(
            "/api/telegram/webapp/session",
            json={"init_data": _signed(8)},
        )
        admin = client.post(
            "/api/telegram/webapp/session",
            json={"init_data": _signed(5)},
        )
    assert allowed.status_code == 200
    assert allowed.json()["role"] == "ALLOWED"
    assert allowed.json()["telegramUserId"] == 77
    assert stranger.status_code == 403
    assert admin.status_code == 200
    assert admin.json()["role"] == "ADMIN"


def test_client_log_is_a_warning_and_rejects_a_bad_signature(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr("app.webapp.auth.validate_init_data", _validate_at_fixed_time)
    app = create_app(_settings(), start_runtime=False)
    app.state.repository = Members({77})
    with TestClient(app) as client:
        denied = client.post("/api/client-log", json={"lines": ["упало"]})
        with caplog.at_level("WARNING", logger="max_bridge"):
            accepted = client.post(
                "/api/client-log",
                json={"lines": ["gesture 1 down", "TypeError x"]},
                headers={"X-Telegram-Init-Data": _signed(77)},
            )
            tapped = client.post(
                "/api/client-log",
                json={"lines": ["[EditTap] pointerup reject NODE"]},
                headers={"X-Telegram-Init-Data": _signed(77)},
            )
    assert denied.status_code == 401
    assert accepted.status_code == 204
    assert tapped.status_code == 204
    assert any(
        "сбой страницы" in record.message and "user=77" in record.message
        for record in caplog.records
    )
    assert any(
        "правка" in record.message and "[EditTap] pointerup reject NODE" in record.message
        for record in caplog.records
    )


def test_client_log_rate_limit_is_per_user_and_keeps_size_caps(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr("app.webapp.auth.validate_init_data", _validate_at_fixed_time)
    clock = {"now": 1000.0}
    monkeypatch.setattr("app.api.time.monotonic", lambda: clock["now"])
    app = create_app(_settings(), start_runtime=False)
    app.state.repository = Members({77, 78})
    headers = {"X-Telegram-Init-Data": _signed(77)}
    with TestClient(app) as client:
        with caplog.at_level("WARNING", logger="max_bridge"):
            for index in range(10):
                accepted = client.post(
                    "/api/client-log",
                    json={"lines": [f"ok {index}"]},
                    headers=headers,
                )
                assert accepted.status_code == 204
            blocked = client.post(
                "/api/client-log",
                json={"lines": ["too many"]},
                headers=headers,
            )
            other = client.post(
                "/api/client-log",
                json={"lines": ["other user"]},
                headers={"X-Telegram-Init-Data": _signed(78)},
            )
            clock["now"] = 1006.0
            later = client.post(
                "/api/client-log",
                json={"lines": ["after refill"]},
                headers=headers,
            )
            long_line = "я" * 200
            capped = client.post(
                "/api/client-log",
                json={"lines": [long_line, *[f"line {index}" for index in range(30)]]},
                headers={"X-Telegram-Init-Data": _signed(78)},
            )
    assert blocked.status_code == 429
    assert other.status_code == 204
    assert later.status_code == 204
    assert capped.status_code == 204
    assert not any("too many" in record.message for record in caplog.records)
    assert any("after refill" in record.message for record in caplog.records)
    capped_record = next(record.message for record in caplog.records if "line 0" in record.message)
    assert "я" * 180 in capped_record
    assert "я" * 181 not in capped_record
    assert "line 22" in capped_record
    assert "line 23" not in capped_record


def test_client_log_limiter_evicts_idle_buckets_and_caps_size() -> None:
    limiter = ClientLogLimiter()
    assert limiter.allow(1, 0.0)
    assert limiter.allow(2, 10.0)
    assert limiter.allow(3, 121.0)
    assert 1 not in limiter._buckets
    assert 2 in limiter._buckets
    assert 3 in limiter._buckets

    capped = ClientLogLimiter()
    for user_id in range(1001):
        assert capped.allow(user_id, 0.0)
    assert len(capped._buckets) == 1000
    assert 0 not in capped._buckets
    assert 1 in capped._buckets
    assert 1000 in capped._buckets


def test_socket_closes_on_bad_init_data() -> None:
    app = create_app(_settings(), start_runtime=False)
    with TestClient(app) as client:
        with pytest.raises(WebSocketDisconnect) as caught:
            with client.websocket_connect("/api/ws") as socket:
                socket.send_json({"initData": "bad"})
                socket.receive_text()
    assert caught.value.code == 4401


def _validate_at_fixed_time(
    init_data_raw: str,
    bot_token: str,
    max_age_seconds: int,
    now_ms: int | None = None,
):
    """Та же проверка, но время зафиксировано, чтобы подпись из теста не протухала.

    Args:
        init_data_raw: initData.
        bot_token: Токен.
        max_age_seconds: Окно свежести.
        now_ms: Игнорируется.

    Returns:
        Профиль.
    """
    del now_ms
    return validate_init_data(init_data_raw, bot_token, max_age_seconds, now_ms=NOW_MS)
