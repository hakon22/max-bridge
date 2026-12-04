"""Лог в консоль и, если каталог доступен, в файл с московским временем.

По духу это LoggerService из am-projects: у каждого класса свой тег,
в сообщение не попадает текст переписки и токены.
"""

import logging
from datetime import datetime
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from zoneinfo import ZoneInfo

from app.config import Settings

MOSCOW = ZoneInfo("Europe/Moscow")


class MoscowFormatter(logging.Formatter):
    """Форматтер, который пишет время в Europe/Moscow."""

    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        """Форматирует время записи.

        Args:
            record: Запись лога.
            datefmt: Не используется, формат фиксированный.

        Returns:
            Строка времени.
        """
        moment = datetime.fromtimestamp(record.created, MOSCOW)
        return moment.strftime("%Y-%m-%d %H:%M:%S")


class Log:
    """Тонкая обёртка: log.info(тег, текст, подробности)."""

    def debug(self, tag: str, message: str, *details: object) -> None:
        """Пишет debug. Сюда уходит то, что не ошибка, например TOPIC_NOT_MODIFIED.

        Args:
            tag: Имя класса.
            message: Что произошло.
            details: Дополнительные куски.
        """
        logging.getLogger("max_bridge").debug("%s", _render(tag, message, details))

    def info(self, tag: str, message: str, *details: object) -> None:
        """Пишет info.

        Args:
            tag: Имя класса.
            message: Что произошло.
            details: Дополнительные куски, склеиваются через пробел.
        """
        logging.getLogger("max_bridge").info("%s", _render(tag, message, details))

    def warning(self, tag: str, message: str, *details: object) -> None:
        """Пишет warning.

        Args:
            tag: Имя класса.
            message: Что произошло.
            details: Дополнительные куски.
        """
        logging.getLogger("max_bridge").warning("%s", _render(tag, message, details))

    def error(self, tag: str, message: str, *details: object) -> None:
        """Пишет error. Если среди подробностей есть исключение, приложит traceback.

        Args:
            tag: Имя класса.
            message: Что сломалось.
            details: Дополнительные куски или исключение.
        """
        found = next((item for item in details if isinstance(item, BaseException)), None)
        logging.getLogger("max_bridge").error(
            "%s",
            _render(tag, message, details),
            exc_info=found,
        )


def _render(tag: str, message: str, details: tuple[object, ...]) -> str:
    """Собирает одну строку лога.

    Args:
        tag: Имя класса.
        message: Основной текст.
        details: Хвост сообщения.

    Returns:
        Готовая строка.
    """
    extra = " ".join(_detail_text(item) for item in details)
    if extra:
        return f"[{tag}] {message} {extra}"
    return f"[{tag}] {message}"


def _detail_text(item: object) -> str:
    """Превращает подробность в короткий текст.

    Args:
        item: Что передали в лог.

    Returns:
        Текст без перевода строк traceback: сам traceback пишет logging.
    """
    if isinstance(item, BaseException):
        return str(item)
    return str(item)


def configure_logging(settings: Settings) -> Log:
    """Настраивает логи один раз.

    Args:
        settings: Откуда взять уровень и каталог файлов.

    Returns:
        Объект, которым пользуются классы.
    """
    logger = logging.getLogger("max_bridge")
    if logger.handlers:
        return Log()

    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    logger.setLevel(level)
    formatter = MoscowFormatter("%(asctime)s %(levelname)s %(message)s")

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    logger.addHandler(console)

    try:
        directory = Path(settings.log_dir)
        directory.mkdir(parents=True, exist_ok=True)
        file_handler = TimedRotatingFileHandler(
            directory / "max-bridge.log",
            when="midnight",
            backupCount=14,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except OSError:
        logger.warning("[%s] %s", "Log", f"каталог логов недоступен: {settings.log_dir}")

    logging.getLogger("aiogram").setLevel(logging.INFO)
    logging.getLogger("pymax").setLevel(level)
    logger.propagate = False
    return Log()


log = Log()
