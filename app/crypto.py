"""Шифрование сессии MAX перед записью в PostgreSQL.

Ключ лежит только в окружении. В базе остаётся шифротекст Fernet.
"""

from cryptography.fernet import Fernet, InvalidToken


class SessionCipherError(Exception):
    """Ключ не подходит или данные в базе повреждены."""


class SessionCipher:
    """Шифрует и расшифровывает JSON сессии."""

    def __init__(self, key: str) -> None:
        """Готовит Fernet.

        Args:
            key: SESSION_ENCRYPTION_KEY, url-safe base64 от 32 байт.

        Raises:
            SessionCipherError: Ключ пустой или не является ключом Fernet.
        """
        raw = key.strip()
        if not raw:
            raise SessionCipherError("SESSION_ENCRYPTION_KEY не задан")
        try:
            self._fernet = Fernet(raw.encode("utf-8"))
        except (ValueError, TypeError) as error:
            raise SessionCipherError("SESSION_ENCRYPTION_KEY не похож на ключ Fernet") from error

    def encrypt(self, payload: str) -> bytes:
        """Шифрует текст сессии.

        Args:
            payload: JSON SessionInfo.

        Returns:
            Токен Fernet.
        """
        return self._fernet.encrypt(payload.encode("utf-8"))

    def decrypt(self, payload: bytes) -> str:
        """Расшифровывает текст сессии.

        Args:
            payload: Токен из базы.

        Returns:
            JSON SessionInfo.

        Raises:
            SessionCipherError: Ключ другой или данные битые.
        """
        try:
            return self._fernet.decrypt(payload).decode("utf-8")
        except (InvalidToken, ValueError) as error:
            raise SessionCipherError("не удалось расшифровать сессию MAX") from error
