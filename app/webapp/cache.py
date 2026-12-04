"""Временные файлы Mini App. Это не архив переписки: ссылка протухает, файл удаляется."""

import asyncio
import gzip
import time
from pathlib import Path

from app.constants import MEDIA_SIZE_LIMIT_BYTES, WEB_MEDIA_TTL_SECONDS
from app.media_cache import MediaDownloadError, MediaTooLargeError, download_url


def http_url(value: object) -> str | None:
    """Оставляет только http(s)-ссылку.

    Args:
        value: То, что прислал MAX.

    Returns:
        Ссылка или None.
    """
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if cleaned.startswith("https://") or cleaned.startswith("http://"):
        return cleaned
    return None


def sniff_media_type(payload: bytes) -> str:
    """Угадывает Content-Type по началу файла.

    Args:
        payload: Начало файла.

    Returns:
        MIME. Незнакомое начало отдаётся как поток байтов.
    """
    if payload.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if payload.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if payload.startswith(b"GIF8"):
        return "image/gif"
    if payload.startswith(b"RIFF") and payload[8:12] == b"WEBP":
        return "image/webp"
    if payload.startswith(b"OggS"):
        return "audio/ogg"
    if payload.startswith(b"ID3") or payload[:2] == b"\xff\xfb":
        return "audio/mpeg"
    if len(payload) >= 12 and payload[4:8] == b"ftyp":
        return "video/mp4"
    if payload.startswith(b"{") or payload.startswith(b"["):
        return "application/json"
    return "application/octet-stream"


def _proxy_dir(directory: Path) -> Path:
    """Каталог прокси внутри MEDIA_CACHE_DIR.

    Args:
        directory: Корень кэша.

    Returns:
        Существующий подкаталог.
    """
    folder = directory / "proxy"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


_locks: dict[str, asyncio.Lock] = {}


def _lock_for(digest: str) -> asyncio.Lock:
    """Один замок на ключ, чтобы два запроса не писали один файл сразу.

    Args:
        digest: Имя файла в кэше.

    Returns:
        Замок этого ключа.
    """
    lock = _locks.get(digest)
    if lock is None:
        lock = asyncio.Lock()
        _locks[digest] = lock
    return lock


def unwrap_lottie(path: Path) -> None:
    """Если стикер пришёл gzip-ом (.tgs), разворачивает его в JSON.

    Args:
        path: Уже скачанный файл.
    """
    try:
        payload = path.read_bytes()
    except OSError:
        return
    if not payload.startswith(b"\x1f\x8b"):
        return
    try:
        plain = gzip.decompress(payload)
    except OSError:
        return
    path.write_bytes(plain)


def sweep_expired(directory: Path, ttl: int = WEB_MEDIA_TTL_SECONDS) -> None:
    """Удаляет прокси-файлы старше ttl.

    Args:
        directory: Корень кэша.
        ttl: Сколько секунд файл считается годным.
    """
    folder = directory / "proxy"
    if not folder.is_dir():
        return
    cutoff = time.time() - ttl
    for path in folder.iterdir():
        if not path.is_file():
            continue
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
        except OSError:
            continue


async def cached_download(
    directory: Path,
    key: str,
    url: str,
    *,
    ttl: int = WEB_MEDIA_TTL_SECONDS,
    fetch=download_url,
    lottie: bool = False,
) -> Path | None:
    """Скачивает ссылку один раз и отдаёт путь, пока файл не протух.

    Пишет во временный файл и переименовывает его в конце, чтобы отдача
    не увидела недописанный файл и не ошиблась в Content-Length.

    Args:
        directory: MEDIA_CACHE_DIR.
        key: Стабильный ключ, обычно хеш ссылки.
        url: Прямая ссылка MAX.
        ttl: Срок годности файла.
        fetch: Чем качать. В тестах подменяется.
        lottie: Развернуть gzip-стикер в JSON.

    Returns:
        Путь к файлу или None, если скачать не удалось.
    """
    import hashlib

    folder = _proxy_dir(directory)
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    path = folder / digest
    async with _lock_for(digest):
        if path.is_file():
            try:
                age = time.time() - path.stat().st_mtime
                size = path.stat().st_size
            except OSError:
                age = ttl
                size = 0
            if age < ttl and size > 0:
                return path
            path.unlink(missing_ok=True)
        sweep_expired(directory, ttl)
        temporary = folder / f"{digest}.part"
        try:
            await fetch(url, temporary, MEDIA_SIZE_LIMIT_BYTES)
            if lottie:
                unwrap_lottie(temporary)
            if not temporary.is_file() or temporary.stat().st_size == 0:
                temporary.unlink(missing_ok=True)
                return None
            temporary.replace(path)
        except (MediaDownloadError, MediaTooLargeError, OSError):
            temporary.unlink(missing_ok=True)
            path.unlink(missing_ok=True)
            return None
    return path
