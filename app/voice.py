"""Голос между Telegram и MAX.

Проверено по исходникам PyMax 2.5 (мобильный TCP-клиент, вход по SMS, не веб):

- Входящее голосовое — вложение AUDIO. У него есть url, audio_id, token,
  duration и waveform. Отдельного метода «скачать по token» в библиотеке нет.
  Если сервер прислал url, файл скачивается и уходит в Telegram как voice.
  Если url пустой, в тему пишется текст: голосовое пришло без файла.
  Так ведут себя веб-мосты, и этот путь оставлен явно, а не спрятан.
- Исходящее голосовое — класс Voice. Библиотека грузит готовый OGG/Opus
  и не перекодирует. Голосовые Telegram уже в этом формате.
- Кружок Telegram уходит как VideoNote, тоже без перекодирования.

Живой аккаунт MAX отсюда не вызвать. Первое настоящее голосовое либо
придёт файлом, либо оставит в логе строку «voice without url».
"""

from enum import StrEnum


class VoiceReceivePlan(StrEnum):
    """Что делать с входящим AUDIO."""

    DOWNLOAD = "DOWNLOAD"
    TEXT_ONLY = "TEXT_ONLY"


def plan_voice_receive(url: str | None) -> VoiceReceivePlan:
    """Решает, есть ли у голосового файл.

    Args:
        url: AudioAttachment.url. None и пустая строка — файла нет.

    Returns:
        DOWNLOAD или TEXT_ONLY.
    """
    if url and url.strip():
        return VoiceReceivePlan.DOWNLOAD
    return VoiceReceivePlan.TEXT_ONLY


def telegram_voice_is_ogg(mime_type: str | None, file_name: str | None) -> bool:
    """Понимает, можно ли отдать файл в MAX как Voice.

    Args:
        mime_type: MIME из Telegram.
        file_name: Имя файла, если оно есть.

    Returns:
        True для OGG/Opus.
    """
    if mime_type in {"audio/ogg", "audio/opus"}:
        return True
    name = (file_name or "").lower()
    return name.endswith(".ogg") or name.endswith(".opus")


def looks_like_ogg(payload: bytes) -> bool:
    """Проверяет заголовок OggS, чтобы не слать в Telegram voice чужой контейнер.

    Args:
        payload: Начало файла или файл целиком.

    Returns:
        True, если байты начинаются с OggS.
    """
    return payload.startswith(b"OggS")
