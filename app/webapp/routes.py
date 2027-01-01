"""HTTP Mini App. Каждый запрос ещё раз проверяет initData и белый список."""

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from app.webapp.auth import WebAppAuthError, read_init_data, viewer_from_init_data
from app.webapp.cache import browser_audio
from app.webapp.link_service import LinkServiceError, WebAppLinkService
from app.webapp.service import WebAppError, media_type_of


def register_webapp(api_router: APIRouter) -> None:
    """Добавляет чаты, историю, отправку и прокси файлов.

    Args:
        api_router: Общий роутер с префиксом не нужен: пути уже с /api.
    """
    api_router.add_api_route("/api/contacts", contact_list, methods=["GET"])
    api_router.add_api_route("/api/chats/open", open_chat, methods=["POST"])
    api_router.add_api_route("/api/chats", chat_list, methods=["GET"])
    api_router.add_api_route("/api/search", message_search, methods=["GET"])
    api_router.add_api_route("/api/chats/{chat_id}/presence", chat_presence, methods=["GET"])
    api_router.add_api_route("/api/chats/{chat_id}/messages", chat_messages, methods=["GET"])
    api_router.add_api_route("/api/chats/{chat_id}/messages", post_message, methods=["POST"])
    api_router.add_api_route(
        "/api/chats/{chat_id}/messages/{message_id}",
        patch_message,
        methods=["PATCH"],
    )
    api_router.add_api_route(
        "/api/chats/{chat_id}/messages/{message_id}",
        remove_message,
        methods=["DELETE"],
    )
    api_router.add_api_route("/api/chats/{chat_id}/read", mark_read, methods=["POST"])
    api_router.add_api_route(
        "/api/chats/{chat_id}/reactions/allowed",
        reactions_allowed,
        methods=["GET"],
    )
    api_router.add_api_route(
        "/api/chats/{chat_id}/messages/{message_id}/reactions",
        post_reaction,
        methods=["POST"],
    )
    api_router.add_api_route("/api/avatars/{kind}/{entity_id}", avatar, methods=["GET"])
    api_router.add_api_route("/api/media/{chat_id}/{message_id}/{index}", media, methods=["GET"])
    api_router.add_api_route("/api/auth/max/status", max_auth_status, methods=["GET"])
    api_router.add_api_route("/api/auth/max/start", max_auth_start, methods=["POST"])
    api_router.add_api_route("/api/auth/max/code", max_auth_code, methods=["POST"])
    api_router.add_api_route("/api/auth/max/password", max_auth_password, methods=["POST"])
    api_router.add_api_route("/api/auth/max/cancel", max_auth_cancel, methods=["POST"])
    api_router.add_api_route("/api/auth/max/unlink", max_auth_unlink, methods=["POST"])


async def max_auth_status(request: Request) -> dict:
    """Шаг входа MAX и признак привязки.

    Args:
        request: initData.

    Returns:
        linked, step и прочие поля.
    """
    viewer = await _viewer(request)
    service = _link_service(request)
    return await service.status(viewer.telegram_id)


async def max_auth_start(request: Request) -> dict:
    """Запрашивает SMS на номер.

    Args:
        request: JSON с phone.

    Returns:
        step code.
    """
    viewer = await _viewer(request)
    service = _link_service(request)
    body = await request.json()
    phone = body.get("phone")
    try:
        return await service.start(viewer.telegram_id, str(phone or ""))
    except LinkServiceError as error:
        raise HTTPException(status_code=error.status, detail=error.detail) from error


async def max_auth_code(request: Request) -> dict:
    """Передаёт SMS-код в PyMax.

    Args:
        request: JSON с code.

    Returns:
        ok.
    """
    viewer = await _viewer(request)
    service = _link_service(request)
    body = await request.json()
    code = str(body.get("code") or "")
    try:
        return service.submit_code(viewer.telegram_id, code)
    except LinkServiceError as error:
        raise HTTPException(status_code=error.status, detail=error.detail) from error


async def max_auth_password(request: Request) -> dict:
    """Передаёт пароль 2FA.

    Args:
        request: JSON с password.

    Returns:
        ok.
    """
    viewer = await _viewer(request)
    service = _link_service(request)
    body = await request.json()
    password = str(body.get("password") or "")
    try:
        return service.submit_password(viewer.telegram_id, password)
    except LinkServiceError as error:
        raise HTTPException(status_code=error.status, detail=error.detail) from error


async def max_auth_cancel(request: Request) -> dict:
    """Отменяет незавершённый вход.

    Args:
        request: initData.

    Returns:
        ok.
    """
    viewer = await _viewer(request)
    service = _link_service(request)
    return await service.cancel(viewer.telegram_id)


async def max_auth_unlink(request: Request) -> dict:
    """Отвязывает MAX.

    Args:
        request: initData.

    Returns:
        ok.
    """
    viewer = await _viewer(request)
    service = _link_service(request)
    try:
        return await service.unlink(viewer.telegram_id)
    except LinkServiceError as error:
        raise HTTPException(status_code=error.status, detail=error.detail) from error


async def chat_list(
    request: Request,
    fresh: int = Query(default=0),
) -> dict:
    """Список чатов своего аккаунта MAX.

    Args:
        request: Запрос с initData.
        fresh: 1 — не верить короткому кэшу имён.

    Returns:
        Папки и чаты.
    """
    viewer = await _viewer(request)
    service = _service(request)
    try:
        return await service.chats(viewer.telegram_id, force=bool(fresh))
    except WebAppError as error:
        raise _http(error) from error


async def contact_list(request: Request, q: str = Query(default="")) -> dict:
    """Контакты MAX для нового чата.

    Args:
        request: Запрос с initData.
        q: Поиск.

    Returns:
        Список контактов.
    """
    viewer = await _viewer(request)
    service = _service(request)
    try:
        return await service.contacts(viewer.telegram_id, q)
    except WebAppError as error:
        raise _http(error) from error


async def open_chat(request: Request) -> dict:
    """Новый диалог по номеру или id контакта.

    Args:
        request: JSON с phone или userId.

    Returns:
        Чат, который надо открыть.
    """
    viewer = await _viewer(request)
    service = _service(request)
    body = await request.json()
    phone = body.get("phone")
    try:
        user_id = parse_max_id(body.get("userId"))
    except ValueError as error:
        raise HTTPException(status_code=400, detail="contact") from error
    try:
        return await service.start_chat(
            viewer.telegram_id,
            phone=str(phone) if phone else None,
            user_id=user_id,
        )
    except WebAppError as error:
        raise _http(error) from error


async def chat_presence(chat_id: int, request: Request) -> dict:
    """Статус присутствия собеседника в личном диалоге.

    Args:
        chat_id: Чат MAX.
        request: Запрос с initData.

    Returns:
        online, seenMs, hidden.
    """
    viewer = await _viewer(request)
    service = _service(request)
    try:
        return await service.dialog_presence(viewer.telegram_id, chat_id)
    except WebAppError as error:
        raise _http(error) from error


async def message_search(
    request: Request,
    q: str = Query(default=""),
    chat_id: int | None = Query(default=None, alias="chatId"),
    before_ms: int | None = Query(default=None, alias="beforeMs"),
    before_id: int | None = Query(default=None, alias="beforeId"),
    limit: int | None = Query(default=None),
) -> dict:
    """Поиск сообщений аккаунта, который открыл Mini App.

    Args:
        request: Запрос с initData.
        q: Строка поиска.
        chat_id: Чат или пусто для всех чатов.
        before_ms: Курсор времени.
        before_id: Курсор id.
        limit: Размер страницы.

    Returns:
        hits, total, hasMore.
    """
    viewer = await _viewer(request)
    service = _service(request)
    try:
        return await service.search_messages(
            viewer.telegram_id,
            q,
            chat_id=chat_id,
            before_ms=before_ms,
            before_id=before_id,
            limit=limit,
        )
    except WebAppError as error:
        raise _http(error) from error


async def chat_messages(
    chat_id: int,
    request: Request,
    before: int | None = Query(default=None),
    around: int | None = Query(default=None),
) -> dict:
    """Страница истории чата.

    Args:
        chat_id: Чат MAX.
        request: Запрос с initData.
        before: Миллисекунды, старше которых нужна страница.
        around: Сообщение, вокруг которого нужна страница.

    Returns:
        Сообщения и hasMore.
    """
    viewer = await _viewer(request)
    service = _service(request)
    try:
        return await service.messages(
            viewer.telegram_id,
            chat_id,
            before,
            around=around,
        )
    except WebAppError as error:
        raise _http(error) from error


async def post_message(chat_id: int, request: Request) -> dict:
    """Текст JSON или форма с файлами и голосовым.

    Args:
        chat_id: Чат MAX.
        request: Тело сообщения.

    Returns:
        Отправленное сообщение.
    """
    viewer = await _viewer(request)
    service = _service(request)
    text, reply_to, files, voice, duration = await _outgoing(request)
    try:
        return await service.send(
            viewer.telegram_id,
            chat_id,
            text,
            reply_to,
            files,
            voice,
            duration,
        )
    except WebAppError as error:
        raise _http(error) from error


async def patch_message(chat_id: int, message_id: int, request: Request) -> dict:
    """Правит своё сообщение.

    Args:
        chat_id: Чат MAX.
        message_id: Сообщение.
        request: JSON с text.

    Returns:
        Обновлённое сообщение.
    """
    viewer = await _viewer(request)
    service = _service(request)
    body = await request.json()
    try:
        return await service.edit(
            viewer.telegram_id,
            chat_id,
            message_id,
            str(body.get("text") or ""),
        )
    except WebAppError as error:
        raise _http(error) from error


async def remove_message(chat_id: int, message_id: int, request: Request) -> dict:
    """Удаляет своё сообщение у всех или только у себя.

    Args:
        chat_id: Чат MAX.
        message_id: Сообщение.
        request: JSON с forMe.

    Returns:
        ok.
    """
    viewer = await _viewer(request)
    service = _service(request)
    for_me = False
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        body = await request.json()
        for_me = bool(body.get("forMe"))
    try:
        return await service.delete(viewer.telegram_id, chat_id, message_id, for_me)
    except WebAppError as error:
        raise _http(error) from error


async def reactions_allowed(chat_id: int, request: Request) -> dict:
    """Список emoji, которые MAX разрешает в этом чате.

    Args:
        chat_id: Чат MAX.
        request: initData.

    Returns:
        emoji.
    """
    viewer = await _viewer(request)
    service = _service(request)
    try:
        return await service.reactions_catalog(viewer.telegram_id, chat_id)
    except WebAppError as error:
        raise _http(error) from error


async def post_reaction(chat_id: int, message_id: int, request: Request) -> dict:
    """Ставит или снимает реакцию на сообщении.

    Args:
        chat_id: Чат MAX.
        message_id: Сообщение.
        request: JSON с emoji.

    Returns:
        reactions.
    """
    viewer = await _viewer(request)
    service = _service(request)
    body = await request.json()
    raw = body.get("emoji")
    emoji = None if raw is None else str(raw)
    mine = body.get("currentMine")
    current_mine = None if mine is None else str(mine)
    try:
        return await service.set_reaction(
            viewer.telegram_id,
            chat_id,
            message_id,
            emoji,
            current_mine=current_mine,
        )
    except WebAppError as error:
        raise _http(error) from error


async def mark_read(chat_id: int, request: Request) -> dict:
    """Отмечает сообщения прочитанными.

    Args:
        chat_id: Чат MAX.
        request: JSON с messageId.

    Returns:
        ok.
    """
    viewer = await _viewer(request)
    service = _service(request)
    body = await request.json()
    try:
        message_id = parse_max_id(body.get("messageId"), required=True)
    except ValueError as error:
        raise HTTPException(status_code=400, detail="message_id") from error
    try:
        return await service.mark_read(viewer.telegram_id, chat_id, message_id)
    except WebAppError as error:
        raise _http(error) from error


async def avatar(kind: str, entity_id: int, request: Request) -> FileResponse:
    """Аватар чата или человека через наш процесс.

    Args:
        kind: chat или user.
        entity_id: id.
        request: initData.

    Returns:
        Файл картинки.
    """
    viewer = await _viewer(request)
    service = _service(request)
    try:
        path = await service.open_avatar(viewer.telegram_id, kind, entity_id)
    except WebAppError as error:
        raise _http(error) from error
    if path is None:
        raise HTTPException(status_code=404, detail="no_avatar")
    versioned = bool(request.query_params.get("v"))
    cache = "private, max-age=31536000, immutable" if versioned else "private, max-age=300"
    return FileResponse(
        path,
        media_type=media_type_of(path),
        headers={"Cache-Control": cache},
    )


async def media(
    chat_id: int,
    message_id: int,
    index: int,
    request: Request,
    role: str = Query(default="file"),
) -> FileResponse:
    """Файл вложения. role=poster — кадр видео, role=lottie — json стикера.

    Args:
        chat_id: Чат.
        message_id: Сообщение.
        index: Номер вложения.
        request: initData.
        role: file, poster или lottie.

    Returns:
        Файл.
    """
    if role not in {"file", "poster", "lottie"}:
        raise HTTPException(status_code=400, detail="role")
    forward_raw = request.query_params.get("forward")
    forward_depth = None
    if forward_raw is not None:
        try:
            forward_depth = int(forward_raw)
        except ValueError as error:
            raise HTTPException(status_code=400, detail="forward") from error
        if forward_depth < 0:
            raise HTTPException(status_code=400, detail="forward")
    viewer = await _viewer(request)
    service = _service(request)
    try:
        path = await service.open_media(
            viewer.telegram_id,
            chat_id,
            message_id,
            index,
            role,
            forward_depth=forward_depth,
        )
    except WebAppError as error:
        raise _http(error) from error
    if path is None:
        raise HTTPException(status_code=404, detail="no_media")
    path = await browser_audio(path)
    media_type = "audio/mp4" if path.name.endswith(".m4a") else media_type_of(path)
    headers = {
        "Cache-Control": "private, max-age=3600",
        "Accept-Ranges": "bytes",
    }
    if media_type.startswith("video/") or media_type.startswith("audio/"):
        headers["Content-Disposition"] = "inline"
    return FileResponse(
        path,
        media_type=media_type,
        headers=headers,
    )


async def _viewer(request: Request):
    """Зритель этого запроса.

    Args:
        request: HTTP.

    Returns:
        Viewer.

    Raises:
        HTTPException: 401, 403 или 503.
    """
    settings = request.app.state.settings
    repository = request.app.state.repository
    try:
        return await viewer_from_init_data(read_init_data(request), settings, repository)
    except WebAppAuthError as error:
        raise HTTPException(status_code=error.status, detail=error.detail) from error


def _link_service(request: Request) -> WebAppLinkService:
    """Сервис входа MAX из Mini App.

    Args:
        request: HTTP.

    Returns:
        WebAppLinkService.

    Raises:
        HTTPException: 503.
    """
    service = getattr(request.app.state, "link", None)
    if service is None:
        raise HTTPException(status_code=503, detail="not ready")
    return service


def _service(request: Request):
    """Сервис Mini App. Пока процесс без MAX, его нет.

    Args:
        request: HTTP.

    Returns:
        MiniAppService.

    Raises:
        HTTPException: 503.
    """
    service = getattr(request.app.state, "webapp", None)
    if service is None:
        raise HTTPException(status_code=503, detail="not ready")
    return service


def parse_max_id(raw: object, *, required: bool = False) -> int | None:
    """Читает id MAX из строки или целого. Дробь не принимается.

    Args:
        raw: Поле JSON или формы.
        required: Пустое значение — ошибка.

    Returns:
        Точный int или None.

    Raises:
        ValueError: Это не целое id.
    """
    if raw is None or raw == "":
        if required:
            raise ValueError
        return None
    if isinstance(raw, bool) or isinstance(raw, float):
        raise ValueError
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str):
        text = raw.strip()
        if text.isdigit() or (text.startswith("-") and text[1:].isdigit()):
            return int(text)
    raise ValueError


def _http(error: WebAppError) -> HTTPException:
    """Переводит ошибку сервиса в ответ FastAPI.

    Args:
        error: Ошибка с кодом.

    Returns:
        HTTPException.
    """
    return HTTPException(status_code=error.status, detail=error.detail)


async def _outgoing(request: Request):
    """Разбирает JSON или multipart.

    Args:
        request: Тело.

    Returns:
        Текст, reply, файлы, голосовое и длительность.
    """
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        body = await request.json()
        try:
            reply_to = parse_max_id(body.get("replyTo"))
        except ValueError as error:
            raise HTTPException(status_code=400, detail="reply") from error
        return str(body.get("text") or ""), reply_to, [], None, None
    form = await request.form()
    try:
        reply_to = parse_max_id(form.get("replyTo"))
    except ValueError as error:
        raise HTTPException(status_code=400, detail="reply") from error
    files = [item for item in form.getlist("files") if hasattr(item, "read")]
    voice = form.get("voice")
    if voice is not None and not hasattr(voice, "read"):
        voice = None
    raw_duration = form.get("voiceDuration")
    try:
        duration = int(raw_duration) if raw_duration not in (None, "") else None
    except (TypeError, ValueError):
        duration = None
    return str(form.get("text") or ""), reply_to, files, voice, duration
