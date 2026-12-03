"""Подключение к PostgreSQL."""

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import Settings


def create_engine(settings: Settings) -> AsyncEngine:
    """Открывает пул соединений.

    Args:
        settings: Откуда взять строку подключения.

    Returns:
        Асинхронный движок SQLAlchemy.
    """
    return create_async_engine(settings.async_database_url(), pool_pre_ping=True)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Фабрика коротких сессий. Объекты не протухают сразу после commit.

    Args:
        engine: Движок из create_engine.

    Returns:
        Фабрика AsyncSession.
    """
    return async_sessionmaker(engine, expire_on_commit=False)
