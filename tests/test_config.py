import pytest
from pydantic import ValidationError

from app.config import Settings, SettingsError, get_settings


def test_settings_accept_an_explicit_admin_id() -> None:
    settings = Settings(
        database_url="postgresql://localhost/max_bridge",
        telegram_admin_id=900001,
        _env_file=None,
    )
    assert settings.telegram_admin_id == 900001


def test_zero_admin_id_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(
            database_url="postgresql://localhost/max_bridge",
            telegram_admin_id=0,
            _env_file=None,
        )


def test_placeholder_admin_id_stops_startup(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/max_bridge")
    monkeypatch.setenv("TELEGRAM_ADMIN_ID", "your_telegram_id")
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    try:
        with pytest.raises(SettingsError, match="положительным числом"):
            get_settings()
    finally:
        get_settings.cache_clear()


def test_missing_admin_id_stops_startup(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.delenv("TELEGRAM_ADMIN_ID", raising=False)
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    try:
        with pytest.raises(SettingsError, match="TELEGRAM_ADMIN_ID"):
            get_settings()
    finally:
        get_settings.cache_clear()
