from pathlib import Path

from app.config import Settings
from app.voice import VoiceReceivePlan, looks_like_ogg, plan_voice_receive, telegram_voice_is_ogg
from app.webapp.cache import browser_audio
from app.webapp.service import WebAppError, _prepare_voice


def test_voice_with_url_is_downloaded() -> None:
    assert plan_voice_receive("https://cdn.example/voice.ogg") == VoiceReceivePlan.DOWNLOAD


def test_voice_without_url_stays_text() -> None:
    assert plan_voice_receive(None) == VoiceReceivePlan.TEXT_ONLY
    assert plan_voice_receive("  ") == VoiceReceivePlan.TEXT_ONLY


def test_telegram_voice_ogg_can_go_to_max() -> None:
    assert telegram_voice_is_ogg("audio/ogg", None)
    assert telegram_voice_is_ogg(None, "Voice.OGG")
    assert not telegram_voice_is_ogg("audio/mpeg", "song.mp3")


def test_ogg_header() -> None:
    assert looks_like_ogg(b"OggSrest")
    assert not looks_like_ogg(b"ID3rest")


class _Cache:
    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def allocate(self, suffix: str) -> Path:
        return self.folder / f"out{suffix}"


def test_browser_recording_becomes_ogg(monkeypatch, tmp_path: Path) -> None:
    source = tmp_path / "in.m4a"
    source.write_bytes(b"not-ogg")

    def fake_run(command, **kwargs):
        del kwargs
        Path(command[-1]).write_bytes(b"OggSbody")

    monkeypatch.setattr("subprocess.run", fake_run)
    ready = _prepare_voice(source, _Cache(tmp_path), [])
    assert looks_like_ogg(ready.read_bytes())


def test_missing_ffmpeg_does_not_send_a_file(monkeypatch, tmp_path: Path) -> None:
    source = tmp_path / "in.webm"
    source.write_bytes(b"webm")

    def fake_run(command, **kwargs):
        del command, kwargs
        raise FileNotFoundError

    monkeypatch.setattr("subprocess.run", fake_run)
    try:
        _prepare_voice(source, _Cache(tmp_path), [])
    except WebAppError as error:
        assert error.detail == "voice_convert"
    else:
        raise AssertionError("ожидался отказ")


async def test_converters_call_ffmpeg_at_the_configured_path(monkeypatch, tmp_path: Path) -> None:
    binary = tmp_path / "Program Files" / "ffmpeg.exe"
    binary.parent.mkdir()
    binary.write_bytes(b"")
    settings = Settings(
        database_url="postgresql://localhost/max_bridge",
        telegram_admin_id=1,
        ffmpeg_path=str(binary),
        _env_file=None,
    )
    monkeypatch.setattr("app.config.get_settings", lambda: settings)
    seen: list[str] = []

    def fake_run(command, **kwargs):
        del kwargs
        seen.append(command[0])
        Path(command[-1]).write_bytes(b"OggSxxxx" if command[-1].endswith(".ogg") else b"ftyp")

    monkeypatch.setattr("subprocess.run", fake_run)
    source = tmp_path / "in.m4a"
    source.write_bytes(b"not-ogg")
    _prepare_voice(source, _Cache(tmp_path), [])
    phone = tmp_path / "voice"
    phone.write_bytes(b"OggSbody")
    await browser_audio(phone)
    assert seen == [str(binary), str(binary)]
    assert " " in seen[0]


async def test_ogg_for_the_phone_becomes_m4a(monkeypatch, tmp_path: Path) -> None:
    source = tmp_path / "voice"
    source.write_bytes(b"OggSbody")

    def fake_run(command, **kwargs):
        del kwargs
        Path(command[-1]).write_bytes(b"\x00\x00\x00\x18ftypisom")

    monkeypatch.setattr("subprocess.run", fake_run)
    ready = await browser_audio(source)
    assert ready.name.endswith(".m4a")
    assert ready.read_bytes().startswith(b"\x00\x00\x00\x18ftyp")
