"""HTTP. Сейчас это здоровье, webhook бота и заготовка Mini App."""

import asyncio
import hmac
import json
import time
from collections import OrderedDict

from aiogram.types import Update
from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from app.access import AccessDecision, decide_access
from app.init_data import InitDataError, TelegramWebAppUser, validate_init_data
from app.logging import log
from app.repository import Repository
from app.webapp.auth import (
    WebAppAuthError,
    account_is_linked,
    read_init_data,
    viewer_from_init_data,
)
from app.webapp.routes import register_webapp
from app.whitelist_invites import claim_pending_invite, notify_pending_invite_fulfilled


class InitDataBody(BaseModel):
    """Тело запроса Mini App."""

    init_data: str


class ClientLogBody(BaseModel):
    """Строки, которые страница сохранила перед перезагрузкой."""

    lines: list[str] = []


class ClientLogLimiter:
    """Ведро запросов журнала страницы: около 10 штук в минуту на пользователя.

    Простаивающие вёдра снимаются, число записей не больше 1000.
    """

    def __init__(self) -> None:
        self._buckets: OrderedDict[int, tuple[float, float]] = OrderedDict()

    def allow(self, telegram_id: int, now: float) -> bool:
        """Списывает один запрос, если ведро не пустое.

        Args:
            telegram_id: Пользователь Telegram.
            now: Монотонные секунды.

        Returns:
            Ложь, если лимит уже исчерпан.
        """
        self._prune(now)
        capacity = 10.0
        refill = capacity / 60.0
        tokens, updated = self._buckets.get(telegram_id, (capacity, now))
        tokens = min(capacity, tokens + max(0.0, now - updated) * refill)
        allowed = tokens >= 1.0
        left = tokens - 1.0 if allowed else tokens
        self._buckets[telegram_id] = (left, now)
        self._buckets.move_to_end(telegram_id)
        while len(self._buckets) > 1000:
            self._buckets.popitem(last=False)
        return allowed

    def _prune(self, now: float) -> None:
        """Снимает вёдра, которые не трогали дольше двух окон пополнения.

        Обход идёт с самого давнего касания и останавливается на живой записи.

        Args:
            now: Монотонные секунды.
        """
        idle = 120.0
        while self._buckets:
            _telegram_id, (_tokens, updated) = next(iter(self._buckets.items()))
            if now - updated <= idle:
                return
            self._buckets.popitem(last=False)


def register_http(api_router: APIRouter) -> None:
    """Добавляет маршруты на переданный роутер.

    Args:
        api_router: Роутер FastAPI.
    """
    api_router.add_api_route("/api/health", health, methods=["GET"])
    api_router.add_api_route("/api/telegram/webhook", telegram_webhook, methods=["POST"])
    api_router.add_api_route("/api/telegram/webapp/session", webapp_session, methods=["POST"])
    api_router.add_api_route(
        "/api/telegram/webapp/telegram-web-app.js",
        telegram_webapp_script,
        methods=["GET"],
        include_in_schema=False,
    )
    api_router.add_api_route("/api/client-log", client_log, methods=["POST"])
    api_router.add_api_websocket_route("/api/ws", webapp_socket)
    register_webapp(api_router)


async def health(request: Request) -> dict[str, object]:
    """Проверка, что процесс жив. Базу и бота здесь не трогаем.

    Returns:
        Короткий JSON и при поднятом runtime — состояние сокетов MAX.
    """
    body: dict[str, object] = {"status": "ok"}
    context = getattr(request.app.state, "context", None)
    manager = getattr(context, "max_manager", None) if context is not None else None
    if manager is not None:
        body["max"] = manager.connection_health()
    return body


async def telegram_webapp_script(request: Request) -> Response:
    """Отдаёт WebView локальную копию SDK с проверкой браузерного кэша."""
    asset = request.app.state.telegram_sdk.asset
    headers = {
        "Cache-Control": "no-cache",
        "ETag": asset.etag,
        "X-Content-Type-Options": "nosniff",
    }
    etags = request.headers.getlist("if-none-match")
    if any(
        tag.strip().removeprefix("W/") in {"*", asset.etag}
        for value in etags
        for tag in value.split(",")
    ):
        return Response(status_code=304, headers=headers)
    return Response(asset.content, media_type="text/javascript", headers=headers)


async def telegram_webhook(request: Request) -> Response:
    """Принимает апдейт Telegram, если включён webhook.

    Args:
        request: Запрос nginx.

    Returns:
        200, когда апдейт отдан диспетчеру.
    """
    settings = request.app.state.settings
    secret = settings.telegram_webhook_secret
    if secret:
        header = request.headers.get("x-telegram-bot-api-secret-token", "")
        if not hmac.compare_digest(header, secret):
            return Response(status_code=401)
    context = request.app.state.context
    dispatcher = request.app.state.dispatcher
    if context is None or context.bot is None or dispatcher is None:
        return Response(status_code=503)
    update = Update.model_validate(await request.json(), context={"bot": context.bot})
    await dispatcher.feed_update(context.bot, update)
    return Response(status_code=200)


async def webapp_session(body: InitDataBody, request: Request) -> JSONResponse:
    """Проверяет initData и говорит, пускать ли этого человека в Mini App.

    Args:
        body: initData из Telegram.WebApp.
        request: Нужен, чтобы взять настройки и репозиторий.

    Returns:
        Идентификатор, роль и привязан ли MAX. initData ещё и в cookie,
        чтобы картинки того же домена могли спросить файл.
    """
    settings = request.app.state.settings
    try:
        user = validate_init_data(
            body.init_data,
            settings.telegram_bot_token,
            settings.init_data_max_age_seconds,
        )
    except InitDataError as error:
        raise HTTPException(status_code=401, detail="invalid init data") from error
    repository = request.app.state.repository
    if repository is None:
        raise HTTPException(status_code=503, detail="not ready")
    member = await repository.is_active_member(user.id)
    if not member:
        claim = await claim_pending_invite(
            repository,
            telegram_id=user.id,
            username=user.username,
        )
        if claim is not None:
            member = True
            await notify_pending_invite_fulfilled(
                request.app.state.context.bot if request.app.state.context else None,
                user_telegram_id=user.id,
                user_username=user.username,
                invite=claim.invite,
            )
    decision = decide_access(user.id, settings.telegram_admin_id, member)
    if decision == AccessDecision.IGNORED:
        raise HTTPException(status_code=403, detail="forbidden")
    await _touch_webapp_profile(repository, user, as_admin=decision == AccessDecision.ADMIN)
    linked = await account_is_linked(repository, user.id)
    response = JSONResponse(
        {
            "telegramUserId": user.id,
            "username": user.username,
            "role": decision.value,
            "linked": linked,
        }
    )
    response.set_cookie(
        "mb_init",
        body.init_data,
        max_age=settings.init_data_max_age_seconds,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        path="/",
    )
    return response


async def client_log(body: ClientLogBody, request: Request) -> Response:
    """Пишет сбой страницы в лог. Текст переписки сюда не кладётся.

    Сверх лимита пользователя запрос отбрасывается без записи.

    Args:
        body: Короткие строки с клиента.
        request: Подпись в заголовке.

    Returns:
        Пустой ответ.
    """
    settings = request.app.state.settings
    try:
        viewer = await viewer_from_init_data(
            read_init_data(request),
            settings,
            request.app.state.repository,
        )
    except WebAppAuthError as error:
        raise HTTPException(status_code=error.status, detail=error.detail) from error
    limiter = request.app.state.client_log_limiter
    if not limiter.allow(viewer.telegram_id, time.monotonic()):
        return Response(status_code=429)
    lines = []
    for raw in body.lines[:24]:
        text = " ".join(str(raw).split())[:180]
        if text:
            lines.append(text)
    if lines:
        title = "правка" if any(line.startswith("[EditTap]") for line in lines) else "сбой страницы"
        log.warning("MiniApp", title, f"user={viewer.telegram_id}", *lines)
    return Response(status_code=204)


async def webapp_socket(websocket: WebSocket) -> None:
    """Канал Mini App. Подпись приходит cookie или первым кадром, не адресом.

    Args:
        websocket: Соединение без initData в query.
    """
    from app.webapp.auth import read_init_data

    await websocket.accept()
    settings = websocket.app.state.settings
    init_data = read_init_data(websocket)
    if not init_data:
        init_data = await _first_init_data(websocket)
    try:
        user = validate_init_data(
            init_data,
            settings.telegram_bot_token,
            settings.init_data_max_age_seconds,
        )
    except InitDataError:
        await websocket.close(code=4401)
        return

    repository = websocket.app.state.repository
    if repository is None:
        await websocket.close(code=1013)
        return
    member = await repository.is_active_member(user.id)
    if not member:
        claim = await claim_pending_invite(
            repository,
            telegram_id=user.id,
            username=user.username,
        )
        if claim is not None:
            member = True
            context = websocket.app.state.context
            await notify_pending_invite_fulfilled(
                context.bot if context is not None else None,
                user_telegram_id=user.id,
                user_username=user.username,
                invite=claim.invite,
            )
    decision = decide_access(user.id, settings.telegram_admin_id, member)
    if decision == AccessDecision.IGNORED:
        await websocket.close(code=4403)
        return
    await _touch_webapp_profile(repository, user, as_admin=decision == AccessDecision.ADMIN)
    hub = getattr(websocket.app.state, "hub", None)
    if hub is not None:
        await hub.add(user.id, websocket)
    await websocket.send_json({"type": "ready", "telegramUserId": user.id})
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        return
    finally:
        if hub is not None:
            await hub.discard(user.id, websocket)


async def _first_init_data(websocket: WebSocket) -> str:
    """Читает подпись из первого текстового кадра.

    Args:
        websocket: Уже принятое соединение.

    Returns:
        Строка initData или пустая, если кадр не пришёл.
    """
    try:
        raw = await asyncio.wait_for(websocket.receive_text(), timeout=10)
    except (TimeoutError, WebSocketDisconnect):
        return ""
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return ""
    value = payload.get("initData") if isinstance(payload, dict) else None
    return value.strip() if isinstance(value, str) else ""


async def _touch_webapp_profile(
    repository: Repository,
    user: TelegramWebAppUser,
    *,
    as_admin: bool,
) -> None:
    """Запоминает username при входе в Mini App.

    Args:
        repository: Репозиторий.
        user: Профиль из initData.
        as_admin: Нужна ли роль ADMIN в строке.
    """
    await repository.save_profile(
        user.id,
        user.username,
        user.first_name,
        user.last_name,
        as_admin=as_admin,
    )
