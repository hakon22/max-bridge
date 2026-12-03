"""Точка входа. Один процесс: миграции, бот, клиенты MAX и HTTP."""

import asyncio
from contextlib import asynccontextmanager, suppress

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from fastapi import APIRouter, FastAPI

from app.api import register_http
from app.bot.notifier import UserNotifier
from app.bot.setup import register_handlers, setup_bot_commands
from app.config import Settings, get_settings
from app.context import AppContext
from app.crypto import SessionCipher
from app.database import create_engine, create_session_factory
from app.delivery import Bridge
from app.logging import configure_logging, log
from app.max_runtime.manager import MaxManager
from app.media_cache import MediaCache
from app.migrate import upgrade_database_async
from app.repository import Repository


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

    if settings.telegram_bot_token and cipher is not None:
        bot = Bot(token=settings.telegram_bot_token)
        storage = MemoryStorage()
        dispatcher = Dispatcher(storage=storage)
        me = await bot.get_me()
        context.bot = bot
        context.storage = storage
        context.bot_id = me.id
        bridge = Bridge(repository, bot, settings, MediaCache(settings.media_cache_dir))
        manager = MaxManager(
            repository,
            settings,
            bridge,
            cipher,
            UserNotifier(bot, storage, me.id),
        )
        context.bridge = bridge
        context.max_manager = manager
        register_handlers(dispatcher, context)
        await setup_bot_commands(bot, settings)
        await manager.restore_all()
        if settings.telegram_webhook_url.strip():
            await bot.set_webhook(
                settings.telegram_webhook_url.strip(),
                secret_token=settings.telegram_webhook_secret or None,
                drop_pending_updates=False,
            )
            app.state.dispatcher = dispatcher
            log.info("Server", "Telegram webhook", settings.telegram_webhook_url.strip())
        else:
            await bot.delete_webhook(drop_pending_updates=False)
            app.state.polling = asyncio.create_task(
                dispatcher.start_polling(bot, handle_signals=False)
            )
            log.info("Server", "Telegram long polling")
    else:
        log.warning(
            "Server",
            "бот не запущен: нужен TELEGRAM_BOT_TOKEN и SESSION_ENCRYPTION_KEY",
        )

    log.info("Server", "HTTP слушает", f"port={settings.port}")
    try:
        yield
    finally:
        polling = app.state.polling
        if polling is not None:
            polling.cancel()
            with suppress(asyncio.CancelledError):
                await polling
        if manager is not None:
            await manager.stop_all()
        if bot is not None:
            await bot.session.close()
        await engine.dispose()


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


def main() -> None:
    """Локальный запуск без отдельной команды uvicorn."""
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        create_app(settings),
        host="0.0.0.0",
        port=settings.port,
    )


if __name__ == "__main__":
    main()
