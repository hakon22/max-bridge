"""Коды ошибок входа MAX для Mini App."""

from pymax.auth.exceptions import PasswordAttemptsExceededError
from pymax.exceptions import ApiError

from app.max_runtime.login_flow import NO_2FA_ERROR, login_failure_kind


def login_error_detail(error: BaseException) -> str:
    """Переводит исключение входа в короткий код для клиента.

    Args:
        error: То, чем упал клиент PyMax.

    Returns:
        wrong_code, expired_code, wrong_password, too_many_attempts, flood_wait,
        need_2fa_app или auth_failed.
    """
    kind = login_failure_kind(error)
    if kind == "timeout":
        return "expired_code"
    if kind == "no2fa":
        return "need_2fa_app"
    if isinstance(error, PasswordAttemptsExceededError):
        return "too_many_attempts"
    for current in _causes(error):
        if isinstance(current, ApiError):
            mapped = _api_error_detail(current)
            if mapped is not None:
                return mapped
        text = str(current).lower()
        mapped = _text_error_detail(text)
        if mapped is not None:
            return mapped
    return "auth_failed"


def _api_error_detail(error: ApiError) -> str | None:
    """Сопоставляет поле error ответа MAX.

    Args:
        error: ApiError PyMax.

    Returns:
        Код или None.
    """
    code = (error.error or "").lower()
    blob = " ".join(
        part
        for part in (code, (error.message or "").lower(), (error.localized_message or "").lower())
        if part
    )
    return _text_error_detail(blob)


def _text_error_detail(text: str) -> str | None:
    """Ищет ключевые слова в тексте ошибки.

    Args:
        text: Нижний регистр.

    Returns:
        Код или None.
    """
    if NO_2FA_ERROR in text:
        return "need_2fa_app"
    if "flood" in text or ("too many" in text and "request" in text):
        return "flood_wait"
    if "password" in text and ("wrong" in text or "invalid" in text or "mismatch" in text):
        return "wrong_password"
    if "password" in text and ("attempt" in text or "exhaust" in text):
        return "too_many_attempts"
    if "code" in text and ("wrong" in text or "invalid" in text or "mismatch" in text):
        return "wrong_code"
    if "expired" in text or "timeout" in text:
        return "expired_code"
    return None


def _causes(error: BaseException):
    """Цепочка __cause__ без повторов.

    Args:
        error: Верхнее исключение.

    Yields:
        Исключения.
    """
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__
