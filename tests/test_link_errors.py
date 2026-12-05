from pymax.auth.exceptions import PasswordAttemptsExceededError
from pymax.exceptions import ApiError

from app.max_runtime.login_flow import NO_2FA_ERROR
from app.max_runtime.providers import LoginInputTimeout
from app.webapp.link_errors import login_error_detail


def test_expired_code_from_timeout() -> None:
    assert login_error_detail(LoginInputTimeout()) == "expired_code"


def test_need_2fa_app_code() -> None:
    error = ApiError(opcode=1, error=NO_2FA_ERROR)
    assert login_error_detail(error) == "need_2fa_app"


def test_wrong_password_from_api() -> None:
    error = ApiError(opcode=1, error="auth.password.invalid")
    assert login_error_detail(error) == "wrong_password"


def test_too_many_password_attempts() -> None:
    assert login_error_detail(PasswordAttemptsExceededError()) == "too_many_attempts"


def test_flood_wait_keyword() -> None:
    error = ApiError(opcode=1, message="flood wait 42")
    assert login_error_detail(error) == "flood_wait"
