import hashlib
import hmac
import json
from urllib.parse import urlencode

import pytest

from app.init_data import InitDataError, validate_init_data

TOKEN = "123456:TEST_TOKEN"
NOW_MS = 1_700_000_000_000


def _signed(user_id: int, auth_date: int, token: str = TOKEN) -> str:
    pairs = {
        "auth_date": str(auth_date),
        "query_id": "query",
        "user": json.dumps(
            {"id": user_id, "username": "ivan", "first_name": "Иван"},
            ensure_ascii=False,
            separators=(",", ":"),
        ),
    }
    data_check = "\n".join(f"{key}={pairs[key]}" for key in sorted(pairs))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    digest = hmac.new(secret, data_check.encode(), hashlib.sha256).hexdigest()
    return urlencode({**pairs, "hash": digest})


def test_valid_init_data() -> None:
    raw = _signed(77, NOW_MS // 1000)
    user = validate_init_data(raw, TOKEN, max_age_seconds=1800, now_ms=NOW_MS)
    assert user.id == 77
    assert user.username == "ivan"
    assert user.first_name == "Иван"


def test_tampered_hash_is_rejected() -> None:
    raw = _signed(77, NOW_MS // 1000)
    broken = raw[:-1] + ("0" if raw[-1] != "0" else "1")
    with pytest.raises(InitDataError):
        validate_init_data(broken, TOKEN, max_age_seconds=1800, now_ms=NOW_MS)


def test_expired_init_data_is_rejected() -> None:
    raw = _signed(77, NOW_MS // 1000 - 10_000)
    with pytest.raises(InitDataError):
        validate_init_data(raw, TOKEN, max_age_seconds=1800, now_ms=NOW_MS)


def test_future_auth_date_is_rejected() -> None:
    raw = _signed(77, NOW_MS // 1000 + 120)
    with pytest.raises(InitDataError):
        validate_init_data(raw, TOKEN, max_age_seconds=1800, now_ms=NOW_MS)
