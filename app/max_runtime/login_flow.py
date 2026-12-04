"""Разбор ответа MAX на запрос кода и особых ошибок входа.

Токен запроса в лог не попадает.
"""

from app.max_runtime.providers import LoginInputTimeout

# Аккаунт без пароля 2FA, который MAX не пускает в неофициальный клиент.
NO_2FA_ERROR = "error.profile.active.session.no2fa"

_AUTH_FIELDS = (
    "code_length",
    "request_count_left",
    "request_max_duration",
    "alt_action_duration",
)


def auth_request_details(response: object) -> list[str]:
    """Поля ответа AUTH_REQUEST, кроме токена.

    Args:
        response: StartAuthResponse или объект с model_dump.

    Returns:
        Куски для лога: code_length, request_count_left и что ещё есть, кроме token.
    """
    fields = _response_fields(response)
    details = [f"{name}={fields[name]}" for name in _AUTH_FIELDS if name in fields]
    known = set(_AUTH_FIELDS)
    for key, value in fields.items():
        if key in known or "token" in key.lower():
            continue
        details.append(f"{key}={value}")
    return details


def login_failure_kind(error: BaseException) -> str:
    """Отличает истёкшее ожидание кода и запрет входа без 2FA от прочих сбоев.

    Args:
        error: Исключение, которым закончился клиент.

    Returns:
        timeout, no2fa или other.
    """
    for current in _causes(error):
        if isinstance(current, LoginInputTimeout):
            return "timeout"
        if _is_no2fa(current):
            return "no2fa"
    return "other"


def _response_fields(response: object) -> dict[str, object]:
    """Достаёт поля модели, не требуя конкретного класса PyMax.

    Args:
        response: Ответ запроса кода.

    Returns:
        Словарь полей. Пустой, если это не модель.
    """
    dump = getattr(response, "model_dump", None)
    if callable(dump):
        raw = dump()
        if isinstance(raw, dict):
            return raw
    raw_dict = getattr(response, "__dict__", None)
    if isinstance(raw_dict, dict):
        return {key: value for key, value in raw_dict.items() if not key.startswith("_")}
    return {}


def _is_no2fa(error: BaseException) -> bool:
    """Совпадает ли ошибка с запретом сессии без 2FA.

    Args:
        error: Одно исключение из цепочки.

    Returns:
        True для кода error.profile.active.session.no2fa.
    """
    code = getattr(error, "error", None)
    if code == NO_2FA_ERROR:
        return True
    return NO_2FA_ERROR in str(error)


def _causes(error: BaseException):
    """Само исключение и явная цепочка __cause__.

    Args:
        error: Верхнее исключение.

    Yields:
        Исключения без повторов.
    """
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__
