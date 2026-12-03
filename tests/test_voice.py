from app.voice import VoiceReceivePlan, looks_like_ogg, plan_voice_receive, telegram_voice_is_ogg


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
