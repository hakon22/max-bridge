"""Пауза повторной SMS: PyMax отдаёт миллисекунды, клиенту нужны секунды."""

from types import SimpleNamespace

from app.webapp.link_tracker import resend_seconds_from_duration, sms_meta_from_response


def test_resend_duration_milliseconds() -> None:
    assert resend_seconds_from_duration(59990) == 60
    assert resend_seconds_from_duration(60000) == 60


def test_resend_duration_seconds() -> None:
    assert resend_seconds_from_duration(60) == 60
    assert resend_seconds_from_duration(45) == 45


def test_resend_duration_fallback() -> None:
    assert resend_seconds_from_duration(None) == 60
    assert resend_seconds_from_duration(0) == 60


def test_sms_meta_from_response() -> None:
    response = SimpleNamespace(code_length=6, alt_action_duration=59990)
    meta = sms_meta_from_response(response)
    assert meta.code_length == 6
    assert meta.resend_seconds == 60
