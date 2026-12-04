import logging

import pytest
from pydantic import ValidationError

from app.config import Settings, SettingsError, get_settings, warn_missing_ffmpeg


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


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", "ffmpeg"),
        ("   ", "ffmpeg"),
        ("ffmpeg", "ffmpeg"),
        ("/usr/bin/ffmpeg", "/usr/bin/ffmpeg"),
        ("/usr/bin", "/usr/bin/ffmpeg"),
        (r"C:\Program Files\ffmpeg\bin", r"C:\Program Files\ffmpeg\bin\ffmpeg.exe"),
        (
            r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
            r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
        ),
        (
            r'"C:\Program Files\ffmpeg\bin\ffmpeg.exe"',
            r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
        ),
        ("C:/Program Files/ffmpeg/bin", "C:/Program Files/ffmpeg/bin/ffmpeg.exe"),
        (
            "C:/Program Files/ffmpeg/bin/ffmpeg.exe",
            "C:/Program Files/ffmpeg/bin/ffmpeg.exe",
        ),
    ],
)
def test_ffmpeg_path_accepts_a_file_or_a_directory(raw: str, expected: str) -> None:
    settings = _settings(ffmpeg_path=raw)
    assert settings.ffmpeg_binary() == expected


def test_ffmpeg_directory_with_spaces_picks_ffmpeg_exe(tmp_path) -> None:
    folder = tmp_path / "Program Files" / "bin"
    folder.mkdir(parents=True)
    executable = folder / "ffmpeg.exe"
    executable.write_bytes(b"x")
    assert _settings(ffmpeg_path=str(folder)).ffmpeg_binary() == str(executable)


def test_missing_ffmpeg_warns_once(caplog: pytest.LogCaptureFixture) -> None:
    import app.config as config_module

    config_module._ffmpeg_missing_logged = False
    settings = _settings(ffmpeg_path=r"C:\missing ffmpeg\ffmpeg.exe")
    try:
        with caplog.at_level(logging.WARNING, logger="max_bridge"):
            warn_missing_ffmpeg(settings)
            warn_missing_ffmpeg(settings)
        messages = [
            record.message for record in caplog.records if "ffmpeg не найден" in record.message
        ]
        assert messages == [
            "[Server] ffmpeg не найден, голосовые не перекодируются "
            r"C:\missing ffmpeg\ffmpeg.exe"
        ]
    finally:
        config_module._ffmpeg_missing_logged = False


def test_present_ffmpeg_does_not_warn(tmp_path, caplog: pytest.LogCaptureFixture) -> None:
    binary = tmp_path / "ffmpeg"
    binary.write_bytes(b"")
    binary.chmod(0o755)
    with caplog.at_level(logging.WARNING, logger="max_bridge"):
        warn_missing_ffmpeg(_settings(ffmpeg_path=str(binary)))
    assert not any("ffmpeg не найден" in record.message for record in caplog.records)


def _settings(**extra: object) -> Settings:
    values: dict[str, object] = {
        "database_url": "postgresql://localhost/max_bridge",
        "telegram_admin_id": 1,
        "_env_file": None,
    }
    values.update(extra)
    return Settings(**values)


def test_missing_admin_id_stops_startup(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.delenv("TELEGRAM_ADMIN_ID", raising=False)
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    try:
        with pytest.raises(SettingsError, match="TELEGRAM_ADMIN_ID"):
            get_settings()
    finally:
        get_settings.cache_clear()
