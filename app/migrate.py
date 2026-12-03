"""Применение миграций.

Тот же вход использует процесс при старте и команда python -m app.migrate.
"""

import asyncio
from pathlib import Path

from alembic.config import Config

from alembic import command
from app.config import Settings, get_settings


def upgrade_database(settings: Settings) -> None:
    """Поднимает схему до последней миграции.

    Alembic внутри вызывает asyncio.run, поэтому метод запускают из отдельного потока,
    а не из уже идущего event loop.

    Args:
        settings: Откуда взять DATABASE_URL.
    """
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", settings.async_database_url())
    command.upgrade(config, "head")


def main() -> None:
    """Точка входа python -m app.migrate."""
    upgrade_database(get_settings())


if __name__ == "__main__":
    main()


async def upgrade_database_async(settings: Settings) -> None:
    """Применяет миграции, не занимая текущий event loop.

    Args:
        settings: Откуда взять DATABASE_URL.
    """
    await asyncio.to_thread(upgrade_database, settings)
