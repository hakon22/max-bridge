"""Хранилище сессии PyMax. Библиотека зовёт эти методы сама, мы кладём JSON в базу шифром."""

import asyncio

from pymax.session.models import SessionInfo

from app.crypto import SessionCipher
from app.logging import log


class SessionBlob:
    """Чтение и запись шифротекста одного аккаунта."""

    async def read(self) -> bytes | None:
        """Возвращает шифротекст или None, если сессии ещё нет.

        Returns:
            Байты из max_account.session_ciphertext.
        """
        raise NotImplementedError

    async def write(self, payload: bytes | None) -> None:
        """Сохраняет шифротекст.

        Args:
            payload: Токен Fernet или None.
        """
        raise NotImplementedError


class RepositorySessionBlob(SessionBlob):
    """Колонка session_ciphertext конкретного аккаунта."""

    def __init__(self, repository, account_id: int) -> None:
        """Запоминает репозиторий и аккаунт.

        Args:
            repository: Repository с методами read/write ciphertext.
            account_id: max_account.id.
        """
        self._repository = repository
        self._account_id = account_id

    async def read(self) -> bytes | None:
        """Читает шифротекст.

        Returns:
            Байты или None.
        """
        return await self._repository.read_session_ciphertext(self._account_id)

    async def write(self, payload: bytes | None) -> None:
        """Пишет шифротекст.

        Args:
            payload: Токен Fernet или None.
        """
        await self._repository.write_session_ciphertext(self._account_id, payload)


class DatabaseSessionStore:
    """StoreProtocol PyMax поверх зашифрованной колонки."""

    def __init__(self, account_id: int, blob: SessionBlob, cipher: SessionCipher) -> None:
        """Запоминает, куда писать сессию.

        Args:
            account_id: max_account.id, только для лога.
            blob: Доступ к колонке.
            cipher: Шифр из SESSION_ENCRYPTION_KEY.
        """
        self._account_id = account_id
        self._blob = blob
        self._cipher = cipher
        self._cached: SessionInfo | None = None
        self._lock = asyncio.Lock()
        self._tag = "DatabaseSessionStore"

    async def load_session(self) -> SessionInfo | None:
        """Отдаёт сессию для входа.

        Returns:
            SessionInfo или None, если человек ещё не входил.
        """
        async with self._lock:
            if self._cached is not None:
                return self._cached
            raw = await self._blob.read()
            if not raw:
                return None
            self._cached = SessionInfo.model_validate_json(self._cipher.decrypt(raw))
            log.info(self._tag, "сессия прочитана", f"account={self._account_id}")
            return self._cached

    async def save_session(self, session_info: SessionInfo) -> None:
        """Полностью заменяет сессию.

        Args:
            session_info: То, что PyMax просит сохранить.
        """
        async with self._lock:
            self._cached = session_info
            await self._write(session_info)
            log.info(self._tag, "сессия сохранена", f"account={self._account_id}")

    async def update_token(self, old_token: str, new_token: str) -> None:
        """Меняет login token, остальное состояние не трогает.

        Args:
            old_token: Прежний token.
            new_token: Новый token.
        """
        async with self._lock:
            current = self._cached
            if current is None or current.token != old_token:
                loaded = await self._read_unlocked()
                if loaded is None or loaded.token != old_token:
                    return
                current = loaded
            updated = current.model_copy(update={"token": new_token})
            self._cached = updated
            await self._write(updated)

    async def load_session_by_device_id(self, device_id: str) -> SessionInfo | None:
        """Ищет сессию по device id. У аккаунта она одна.

        Args:
            device_id: ID устройства.

        Returns:
            Сессия или None.
        """
        session = await self.load_session()
        if session is None or session.device_id != device_id:
            return None
        return session

    async def load_session_by_phone(self, phone: str) -> SessionInfo | None:
        """Ищет сессию по номеру.

        Args:
            phone: Номер из сессии.

        Returns:
            Сессия или None.
        """
        session = await self.load_session()
        if session is None or session.phone != phone:
            return None
        return session

    async def delete_session(self, token: str) -> None:
        """Стирает сессию, если token совпал.

        Args:
            token: Token, который просит удалить PyMax.
        """
        async with self._lock:
            current = self._cached or await self._read_unlocked()
            if current is not None and current.token != token:
                return
            self._cached = None
            await self._blob.write(None)
            log.info(self._tag, "сессия удалена", f"account={self._account_id}")

    async def close(self) -> None:
        """Освобождать соединение не нужно: его держит общий пул."""
        return None

    async def _read_unlocked(self) -> SessionInfo | None:
        """Читает сессию. Вызывать только под self._lock.

        Returns:
            SessionInfo или None.
        """
        raw = await self._blob.read()
        if not raw:
            return None
        self._cached = SessionInfo.model_validate_json(self._cipher.decrypt(raw))
        return self._cached

    async def _write(self, session_info: SessionInfo) -> None:
        """Шифрует и пишет. Вызывать только под self._lock.

        Args:
            session_info: Актуальная сессия.
        """
        payload = session_info.model_dump_json()
        await self._blob.write(self._cipher.encrypt(payload))
