import pytest
from cryptography.fernet import Fernet
from pymax.session.models import SessionInfo

from app.crypto import SessionCipher, SessionCipherError
from app.max_runtime.store import DatabaseSessionStore


class MemoryBlob:
    """Шифротекст в памяти, вместо колонки базы."""

    def __init__(self) -> None:
        self.value: bytes | None = None

    async def read(self) -> bytes | None:
        return self.value

    async def write(self, payload: bytes | None) -> None:
        self.value = payload


def test_session_roundtrip_and_wrong_key() -> None:
    cipher = SessionCipher(Fernet.generate_key().decode())
    hidden = cipher.encrypt('{"token":"secret"}')
    assert cipher.decrypt(hidden) == '{"token":"secret"}'
    assert b"secret" not in hidden

    other = SessionCipher(Fernet.generate_key().decode())
    with pytest.raises(SessionCipherError):
        other.decrypt(hidden)


def test_empty_key_is_rejected() -> None:
    with pytest.raises(SessionCipherError):
        SessionCipher("  ")


async def test_store_saves_token_update_and_delete() -> None:
    blob = MemoryBlob()
    cipher = SessionCipher(Fernet.generate_key().decode())
    store = DatabaseSessionStore(1, blob, cipher)
    original = SessionInfo(token="token-1", device_id="device", phone="+79990000000")

    await store.save_session(original)
    assert blob.value is not None
    assert b"token-1" not in blob.value

    loaded = await store.load_session()
    assert loaded is not None
    assert loaded.token == "token-1"
    assert loaded.device_id == "device"

    await store.update_token("token-1", "token-2")
    again = DatabaseSessionStore(1, blob, cipher)
    restored = await again.load_session()
    assert restored is not None
    assert restored.token == "token-2"
    assert restored.phone == "+79990000000"

    await again.delete_session("token-2")
    assert await again.load_session() is None
