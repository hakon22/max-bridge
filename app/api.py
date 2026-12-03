"""HTTP. Сейчас это здоровье, webhook бота и заготовка Mini App."""

import hmac

from aiogram.types import Update
from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from pydantic import BaseModel

from app.access import AccessDecision, decide_access
from app.init_data import InitDataError, validate_init_data


class InitDataBody(BaseModel):
    """Тело запроса Mini App."""

    init_data: str


def register_http(api_router: APIRouter) -> None:
    """Добавляет маршруты на переданный роутер.

    Args:
        api_router: Роутер FastAPI.
    """
    api_router.add_api_route("/api/health", health, methods=["GET"])
    api_router.add_api_route("/api/telegram/webhook", telegram_webhook, methods=["POST"])
    api_router.add_api_route("/api/telegram/webapp/session", webapp_session, methods=["POST"])
    api_router.add_api_websocket_route("/api/ws", webapp_socket)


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


async def webapp_session(body: InitDataBody, request: Request) -> dict[str, object]:
    """Проверяет initData и говорит, пускать ли этого человека в Mini App.

    На первом этапе больше ничего не делает: чатов по HTTP ещё нет.

    Args:
        body: initData из Telegram.WebApp.
        request: Нужен, чтобы взять настройки и репозиторий.

    Returns:
        Идентификатор и роль.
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
    return {
        "telegramUserId": user.id,
        "username": user.username,
        "role": decision.value,
    }


async def webapp_socket(websocket: WebSocket) -> None:
    """Канал Mini App. Пока только проверяет initData и отвечает ready.

    Args:
        websocket: Соединение. initData передаётся query-параметром initData.
    """
    settings = websocket.app.state.settings
    init_data = websocket.query_params.get("initData", "")
    try:
        user = validate_init_data(
            init_data,
            settings.telegram_bot_token,
            settings.init_data_max_age_seconds,
        )
    except InitDataError:
        await websocket.accept()
        await websocket.close(code=4401)
        return

    repository = websocket.app.state.repository
    if repository is None:
        await websocket.accept()
        await websocket.close(code=1013)
        return
    member = await repository.is_active_member(user.id)
    decision = decide_access(user.id, settings.telegram_admin_id, member)
    await websocket.accept()
    if decision == AccessDecision.IGNORED:
        await websocket.close(code=4403)
        return
    await websocket.send_json({"type": "ready", "telegramUserId": user.id})
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        return
