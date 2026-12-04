"""Кто открыл Mini App. initData проверяется так же, как у сессии бота."""

from dataclasses import dataclass

from fastapi import Request
from starlette.websockets import WebSocket

from app.access import AccessDecision, decide_access
from app.config import Settings
from app.init_data import InitDataError, validate_init_data
from app.models import MaxAccountStatus


class WebAppAuthError(Exception):
    """initData не подошёл или человека нет в белом списке."""

    def __init__(self, status: int, detail: str) -> None:
        """Запоминает код ответа.

        Args:
            status: HTTP-код.
            detail: Короткая причина для клиента.
        """
        super().__init__(detail)
        self.status = status
        self.detail = detail


@dataclass(frozen=True)
class Viewer:
    """Человек, которого пустили в Mini App."""

    telegram_id: int
    username: str | None
    first_name: str | None
    role: AccessDecision


def read_init_data(request: Request | WebSocket) -> str:
    """Достаёт initData из заголовка, cookie или query.

    Картинки и звук запрашиваются обычным fetch с заголовком.
    Сокет и старые клиенты могут передать initData в query.

    Args:
        request: HTTP-запрос или websocket.

    Returns:
        Сырая строка или пустая, если её нигде нет.
    """
    header = request.headers.get("x-telegram-init-data", "").strip()
    if header:
        return header
    authorization = request.headers.get("authorization", "")
    if authorization.lower().startswith("tma "):
        return authorization[4:].strip()
    cookie = request.cookies.get("mb_init", "").strip()
    if cookie:
        return cookie
    return request.query_params.get("initData", "").strip()


async def viewer_from_init_data(
    init_data: str,
    settings: Settings,
    repository: object | None,
) -> Viewer:
    """Проверяет подпись и белый список.

    Args:
        init_data: Строка Telegram.WebApp.initData.
        settings: Токен бота и окно свежести.
        repository: Белый список. None, пока процесс ещё поднимается.

    Returns:
        Профиль зрителя.

    Raises:
        WebAppAuthError: Подпись плохая, человек чужой или база ещё не готова.
    """
    try:
        user = validate_init_data(
            init_data,
            settings.telegram_bot_token,
            settings.init_data_max_age_seconds,
        )
    except InitDataError as error:
        raise WebAppAuthError(401, "invalid init data") from error
    if repository is None:
        raise WebAppAuthError(503, "not ready")
    member = await repository.is_active_member(user.id)
    decision = decide_access(user.id, settings.telegram_admin_id, member)
    if decision == AccessDecision.IGNORED:
        raise WebAppAuthError(403, "forbidden")
    return Viewer(
        telegram_id=user.id,
        username=user.username,
        first_name=user.first_name,
        role=decision,
    )


async def account_is_linked(repository: object, telegram_id: int) -> bool:
    """Есть ли у человека живая сессия MAX.

    У тестовой подмены белого списка этих методов нет: тогда считаем, что сессии нет.

    Args:
        repository: Репозиторий или его подмена.
        telegram_id: Telegram ID.

    Returns:
        True, если аккаунт в статусе ACTIVE.
    """
    user_getter = getattr(repository, "get_user_by_telegram_id", None)
    account_getter = getattr(repository, "get_max_account_by_user_id", None)
    if user_getter is None or account_getter is None:
        return False
    user = await user_getter(telegram_id)
    if user is None:
        return False
    account = await account_getter(user.id)
    if account is None:
        return False
    status = getattr(account, "status", None)
    value = getattr(status, "value", status)
    return value == MaxAccountStatus.ACTIVE.value
