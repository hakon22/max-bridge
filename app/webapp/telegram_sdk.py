"""Локальная копия Telegram Web App SDK и её обновление при запуске API."""

import asyncio
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

import aiohttp

from app.logging import log

SDK_FILENAME = "telegram-web-app.js"
SDK_URL = "https://telegram.org/js/telegram-web-app.js?65"
SDK_MAX_BYTES = 1024 * 1024
SDK_READ_CHUNK = 64 * 1024
SDK_TIMEOUT_SECONDS = 15
SDK_CONTENT_TYPES = {"application/javascript", "text/javascript"}


class TelegramSdkError(ValueError):
    """Ответ Telegram не прошёл проверку SDK."""


@dataclass(frozen=True)
class TelegramSdkAsset:
    """Скрипт и ETag, рассчитанный по тем же байтам."""

    content: bytes
    etag: str

    @classmethod
    def from_bytes(cls, content: bytes) -> "TelegramSdkAsset":
        """Проверяет, что ответ похож на официальный SDK, и считает ETag."""
        if not content or len(content) > SDK_MAX_BYTES:
            raise TelegramSdkError("недопустимый размер файла")
        try:
            script = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise TelegramSdkError("SDK не в UTF-8") from None
        if script.lstrip().startswith("<") or not all(
            marker in script for marker in ("window.Telegram.WebApp", "initData")
        ):
            raise TelegramSdkError("в ответе нет Telegram Web App SDK")
        return cls(content, f'"{sha256(content).hexdigest()}"')


class TelegramWebAppScript:
    """Раздаёт рабочую копию SDK независимо от результата фоновой загрузки."""

    def __init__(self, cache_dir: Path) -> None:
        self._cache_path = cache_dir / SDK_FILENAME
        bundled = Path(__file__).with_name("static") / SDK_FILENAME
        self.asset = TelegramSdkAsset.from_bytes(bundled.read_bytes())

    def load_cached(self) -> None:
        """Подхватывает сохранённый SDK при запуске процесса."""
        try:
            with self._cache_path.open("rb") as cached:
                self.asset = TelegramSdkAsset.from_bytes(cached.read(SDK_MAX_BYTES + 1))
        except FileNotFoundError:
            return
        except (OSError, TelegramSdkError):
            log.warning("TelegramSdk", "не удалось прочитать кэш SDK, используется копия из образа")

    async def refresh(self, proxy: str | None) -> None:
        """Скачивает SDK через прокси и публикует его после успешного сохранения."""
        if proxy is None:
            log.info("TelegramSdk", "обновление SDK пропущено: HTTPS-прокси не настроен")
            return
        try:
            asset = TelegramSdkAsset.from_bytes(await _download_sdk(proxy))
            await asyncio.to_thread(self._save_cached, asset.content)
        except TelegramSdkError as error:
            log.warning("TelegramSdk", "ответ отклонён, используется локальная копия SDK", error)
            return
        except aiohttp.ClientResponseError as error:
            log.warning(
                "TelegramSdk", "ошибка HTTP, используется локальная копия SDK", error.status
            )
            return
        except (aiohttp.ClientError, OSError, ValueError) as error:
            log.warning("TelegramSdk", "используется локальная копия SDK", type(error).__name__)
            return
        self.asset = asset
        log.info("TelegramSdk", "SDK получен через HTTPS-прокси", f"bytes={len(asset.content)}")

    def _save_cached(self, content: bytes) -> None:
        """Заменяет копию целиком, сохраняя прежний файл при ошибке записи."""
        directory = self._cache_path.parent
        directory.mkdir(parents=True, exist_ok=True)
        staged = NamedTemporaryFile(dir=directory, suffix=".tmp", delete=False)
        staged_path = Path(staged.name)
        try:
            with staged:
                staged.write(content)
            staged_path.replace(self._cache_path)
        finally:
            staged_path.unlink(missing_ok=True)


async def _download_sdk(proxy: str) -> bytes:
    """Получает официальный скрипт с ограничением времени и размера."""
    timeout = aiohttp.ClientTimeout(total=SDK_TIMEOUT_SECONDS)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(SDK_URL, proxy=proxy, allow_redirects=False) as response:
            if response.status != 200:
                raise TelegramSdkError(f"Telegram вернул HTTP {response.status}")
            if response.content_type not in SDK_CONTENT_TYPES:
                raise TelegramSdkError("неверный Content-Type SDK")
            content = bytearray()
            async for chunk in response.content.iter_chunked(SDK_READ_CHUNK):
                content.extend(chunk)
                if len(content) > SDK_MAX_BYTES:
                    raise TelegramSdkError("слишком большой ответ SDK")
    return bytes(content)
