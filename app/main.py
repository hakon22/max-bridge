"""Точка входа. Один процесс: миграции, бот, клиенты MAX и HTTP."""

import app.webapp.pymax_compat  # noqa: F401

import asyncio
from contextlib import asynccontextmanager, suppress

from aiogram import Bot, Dispatcher
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.fsm.storage.memory import MemoryStorage
from fastapi import APIRouter, FastAPI

from app.api import ClientLogLimiter, register_http
from app.bot.notifier import UserNotifier
from app.bot.setup import register_handlers, setup_bot_commands
from app.config import Settings, get_settings, warn_missing_ffmpeg
from app.context import AppContext
from app.crypto import SessionCipher
from app.database import create_engine, create_session_factory
from app.delivery import Bridge
from app.logging import configure_logging, log
from app.max_runtime.login_events import CompositeLoginEvents
from app.max_runtime.manager import MaxManager
from app.media_cache import MediaCache
from app.migrate import upgrade_database_async
from app.repository import Repository
from app.telegram_session import TelegramHttpSession
from app.telegram_setup import (
    TelegramReceiveMode,
    TelegramStartup,
    http_bind_host,
    prepare_telegram_startup,
    proxy_url,
)
from app.tls import install_public_ca
from app.webapp.hub import Hub
from app.webapp.link_service import WebAppLinkService
from app.webapp.link_tracker import LinkAuthTracker
from app.webapp.service import MiniAppService
from app.webapp.telegram_sdk import TelegramWebAppScript

install_public_ca()


def create_app(settings: Settings, *, start_runtime: bool = True) -> FastAPI:
    """Собирает приложение.

    Args:
        settings: Окружение.
        start_runtime: False в тестах HTTP, чтобы не ходить в базу и Telegram.

    Returns:
        FastAPI с маршрутами.
    """
    app = FastAPI(title="max-bridge", lifespan=lifespan)
    app.state.settings = settings
    app.state.start_runtime = start_runtime
    app.state.repository = None
    app.state.context = None
    app.state.dispatcher = None
    app.state.polling = None
    app.state.hub = Hub()
    app.state.webapp = None
    app.state.link = None
    app.state.telegram_sdk = TelegramWebAppScript(settings.telegram_sdk_cache_dir)
    app.state.client_log_limiter = ClientLogLimiter()
    router = APIRouter()
    register_http(router)
    app.include_router(router)
    return app


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Поднимает базу, бота и клиентов MAX. На остановке гасит их.

    Args:
        app: Приложение, в state лежат настройки.
    """
    if not app.state.start_runtime:
        yield
        return

    settings: Settings = app.state.settings
    configure_logging(settings)
    warn_missing_ffmpeg(settings)
    cipher = _cipher(settings)
    engine = create_engine(settings)
    await upgrade_database_async(settings)
    repository = Repository(create_session_factory(engine))
    app.state.repository = repository
    await repository.ensure_admin(settings.telegram_admin_id)

    context = AppContext(settings=settings, repository=repository)
    app.state.context = context
    manager: MaxManager | None = None
    bot: Bot | None = None
    webapp: MiniAppService | None = None
    cache = MediaCache(settings.media_cache_dir)
    sdk = app.state.telegram_sdk
    sdk.load_cached()
    sdk_refresh = asyncio.create_task(
        sdk.refresh(proxy_url(settings.proxy_user, settings.proxy_pass, settings.proxy_host))
    )

    try:
        if settings.telegram_bot_token.strip():
            startup = prepare_telegram_startup(settings)
            if cipher is None:
                log.warning("Server", "бот не запущен: нужен SESSION_ENCRYPTION_KEY")
            else:
                bot = _bot(settings.telegram_bot_token, startup.proxy_url)
                storage = MemoryStorage()
                dispatcher = Dispatcher(storage=storage)
                me = await bot.get_me()
                context.bot = bot
                context.storage = storage
                context.bot_id = me.id
                bridge = Bridge(repository, bot, settings, cache)
                link_tracker = LinkAuthTracker()
                notifier = UserNotifier(bot, storage, me.id)
                manager = MaxManager(
                    repository,
                    settings,
                    bridge,
                    cipher,
                    CompositeLoginEvents(notifier, link_tracker),
                )
                manager.attach_link_tracker(link_tracker)
                webapp = MiniAppService(repository, manager, bridge, app.state.hub, cache)
                manager.attach_webapp(webapp)
                app.state.webapp = webapp
                app.state.link = WebAppLinkService(repository, manager, link_tracker)
                context.bridge = bridge
                context.max_manager = manager
                register_handlers(dispatcher, context)
                await setup_bot_commands(bot, settings)
                await manager.restore_all()
                webapp.start()
                await _open_updates(bot, dispatcher, startup, app)
        else:
            log.warning("Server", "бот не запущен: нужен TELEGRAM_BOT_TOKEN")

        _log_http(settings)
        yield
    finally:
        sdk_refresh.cancel()
        with suppress(asyncio.CancelledError):
            await sdk_refresh
        polling = app.state.polling
        if polling is not None:
            polling.cancel()
            with suppress(asyncio.CancelledError):
                await polling
        if webapp is not None:
            await webapp.stop()
        if manager is not None:
            await manager.stop_all()
        if bot is not None:
            await bot.session.close()
        await engine.dispose()


def _bot(token: str, proxy: str | None) -> Bot:
    """Создаёт бота. Прокси, если он есть, закрывает и методы, и скачивание файлов.

    Args:
        token: Токен BotFather.
        proxy: URL HTTPS-прокси или None.

    Returns:
        Бот с общей aiohttp-сессией.
    """
    session = TelegramHttpSession(proxy) if proxy else AiohttpSession()
    if proxy:
        log.info("Server", "Telegram через HTTPS-прокси")
    else:
        log.info("Server", "Telegram без прокси")
    return Bot(token=token, session=session)


async def _open_updates(
    bot: Bot,
    dispatcher: Dispatcher,
    startup: TelegramStartup,
    app: FastAPI,
) -> None:
    """В development снимает webhook и включает polling. В production ставит webhook.

    Args:
        bot: Уже проверенный get_me бот.
        dispatcher: Диспетчер с обработчиками.
        startup: Режим и секрет.
        app: Сюда кладётся диспетчер или задача polling.
    """
    if startup.mode == TelegramReceiveMode.POLLING:
        await bot.delete_webhook(drop_pending_updates=False)
        app.state.polling = asyncio.create_task(dispatcher.start_polling(bot, handle_signals=False))
        log.info("Server", "Telegram long polling")
        return
    await bot.set_webhook(
        startup.webhook_url,
        secret_token=startup.webhook_secret,
        drop_pending_updates=False,
    )
    app.state.dispatcher = dispatcher
    log.info("Server", "Telegram webhook", startup.webhook_url)


def _log_http(settings: Settings) -> None:
    """Пишет, куда открыт HTTP. В development добавляет адрес в локальной сети.

    Args:
        settings: Порт и необязательный DEV_LAN_HOST.
    """
    log.info("Server", "HTTP слушает", f"http://localhost:{settings.port}")
    lan_host = settings.dev_lan_host.strip()
    if settings.is_production() or not lan_host:
        return
    log.info("Server", "LAN", f"http://{lan_host}:{settings.port}")


def _cipher(settings: Settings) -> SessionCipher | None:
    """Готовит шифр. Пустой ключ не даёт запустить MAX, кривой ключ роняет процесс.

    Args:
        settings: Окружение.

    Returns:
        Шифр или None, если ключ не задан.
    """
    if not settings.session_encryption_key.strip():
        return None
    return SessionCipher(settings.session_encryption_key)


def create_production_app() -> FastAPI:
    """Фабрика для uvicorn.

    Returns:
        Приложение с полным запуском.
    """
    settings = get_settings()
    configure_logging(settings)
    return create_app(settings, start_runtime=True)


def serve_with_reload(settings: Settings) -> bool:
    """В development процесс перечитывает код. На сервере этого нет.

    Args:
        settings: Окружение.

    Returns:
        True, если uvicorn должен следить за каталогом app.
    """
    return not settings.is_production()


def main() -> None:
    """Локальный запуск. В development код перечитывается сам.

    Returns:
        Ничего.
    """
    import uvicorn

    settings = get_settings()
    reload = serve_with_reload(settings)
    options: dict[str, object] = {}
    if reload:
        options["reload_dirs"] = ["app"]
    uvicorn.run(
        "app.main:create_production_app",
        factory=True,
        host=http_bind_host(settings),
        port=settings.port,
        reload=reload,
        **options,
    )


if __name__ == "__main__":
    main()
