"""Общие объекты процесса. Собираются в main и передаются в бота."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from aiogram import Bot
from aiogram.fsm.storage.base import BaseStorage

from app.config import Settings
from app.repository import Repository

if TYPE_CHECKING:
    from app.delivery import Bridge
    from app.max_runtime.manager import MaxManager


@dataclass
class AppContext:
    """То, что нужно обработчикам бота и HTTP."""

    settings: Settings
    repository: Repository
    bot: Bot | None = None
    storage: BaseStorage | None = None
    bot_id: int | None = None
    bridge: "Bridge | None" = None
    max_manager: "MaxManager | None" = field(default=None)
