"""Временные файлы вложений. В базу они не попадают и удаляются после отправки."""

from pathlib import Path
from uuid import uuid4

import aiohttp

from app.tls import install_public_ca, public_ssl_context

install_public_ca()


class MediaTooLargeError(Exception):
    """Файл больше лимита, который бот может переслать."""


class MediaDownloadError(Exception):
    """Файл не скачался."""


class MediaCache:
    """Каталог временных файлов."""

    def __init__(self, directory: str) -> None:
        """Создаёт каталог, если его ещё нет.

        Args:
            directory: MEDIA_CACHE_DIR.
        """
        self._directory = Path(directory)
        self._directory.mkdir(parents=True, exist_ok=True)

    @property
    def directory(self) -> Path:
        """Каталог временных файлов.

        Returns:
            Путь, который задали в MEDIA_CACHE_DIR.
        """
        return self._directory

    def allocate(self, suffix: str) -> Path:
        """Возвращает новый путь. Файл ещё не создан.

        Args:
            suffix: Расширение вместе с точкой или без.

        Returns:
            Путь внутри каталога кэша.
        """
        cleaned = suffix if suffix.startswith(".") else f".{suffix}"
        return self._directory / f"{uuid4().hex}{cleaned}"

    def remove(self, path: Path) -> None:
        """Удаляет файл. Отсутствующий файл — не ошибка.

        Args:
            path: Что удалить.
        """
        path.unlink(missing_ok=True)


async def download_url(url: str, path: Path, size_limit: int) -> None:
    """Скачивает URL на диск и не даёт файлу вырасти больше лимита.

    Args:
        url: Прямая ссылка.
        path: Куда писать.
        size_limit: Потолок в байтах.

    Raises:
        MediaTooLargeError: Файл больше лимита.
        MediaDownloadError: Сеть или не-200.
    """
    timeout = aiohttp.ClientTimeout(total=120)
    written = 0
    connector = aiohttp.TCPConnector(ssl=public_ssl_context())
    try:
        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
            async with session.get(url) as response:
                if response.status >= 400:
                    raise MediaDownloadError(f"HTTP {response.status}")
                with path.open("wb") as handle:
                    async for chunk in response.content.iter_chunked(64 * 1024):
                        written += len(chunk)
                        if written > size_limit:
                            raise MediaTooLargeError()
                        handle.write(chunk)
    except MediaTooLargeError:
        path.unlink(missing_ok=True)
        raise
    except aiohttp.ClientError as error:
        path.unlink(missing_ok=True)
        raise MediaDownloadError(str(error)) from error


def read_prefix(path: Path, count: int = 4) -> bytes:
    """Читает начало файла, чтобы узнать контейнер.

    Args:
        path: Файл на диске.
        count: Сколько байт.

    Returns:
        Начало файла. Короче count, если файл маленький.
    """
    with path.open("rb") as handle:
        return handle.read(count)
