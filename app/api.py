"""HTTP. Сейчас это здоровье, webhook бота и заготовка Mini App."""

import asyncio
import hmac
import json

from aiogram.types import Update
from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from app.access import AccessDecision, decide_access
from app.init_data import InitDataError, validate_init_data
from app.logging import log
from app.webapp.auth import (
    WebAppAuthError,
    account_is_linked,
    read_init_data,
    viewer_from_init_data,
)
from app.webapp.routes import register_webapp


class InitDataBody(BaseModel):
    """Тело запроса Mini App."""

    init_data: str


class ClientLogBody(BaseModel):
    """Строки, которые страница сохранила перед перезагрузкой."""

    lines: list[str] = []


def register_http(api_router: APIRouter) -> None:
    """Добавляет маршруты на переданный роутер.

    Args:
        api_router: Роутер FastAPI.
    """
    api_router.add_api_route("/api/health", health, methods=["GET"])
    api_router.add_api_route("/api/telegram/webhook", telegram_webhook, methods=["POST"])
    api_router.add_api_route("/api/telegram/webapp/session", webapp_session, methods=["POST"])
    api_router.add_api_route("/api/client-log", client_log, methods=["POST"])
    api_router.add_api_websocket_route("/api/ws", webapp_socket)
    register_webapp(api_router)


async def health() -> dict[str, str]:
    """Проверка, что процесс жив. Базу и бота здесь не трогаем.

    Returns:
        Короткий JSON.
    """
    return {"status": "ok"}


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
    decision = decide_access(user.id, settings.telegram_admin_id, member)
    if decision == AccessDecision.IGNORED:
        raise HTTPException(status_code=403, detail="forbidden")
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
    lines = []
    for raw in body.lines[:24]:
        text = " ".join(str(raw).split())[:180]
        if text:
            lines.append(text)
    if lines:
        log.warning("MiniApp", "сбой страницы", f"user={viewer.telegram_id}", *lines)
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
    decision = decide_access(user.id, settings.telegram_admin_id, member)
    if decision == AccessDecision.IGNORED:
        await websocket.close(code=4403)
        return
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
