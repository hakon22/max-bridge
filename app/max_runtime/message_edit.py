"""Какие сообщения MAX можно править через PyMax 2.5.0.

``Client.edit_message`` при правке одного текста шлёт ``attachments: []``,
и MAX снимает вложения. Сохранять их своим кадром нельзя: PyMax так не делает.
Поэтому правим только сообщения без вложений.
"""

_SKIP_TYPES = {"CONTROL"}


def _attach_type(attach: object) -> str:
    """Тип вложения MAX в верхнем регистре.

    Args:
        attach: Вложение из ``get_message``.

    Returns:
        PHOTO, FILE и другие коды протокола. Пустая строка, если типа нет.
    """
    raw = getattr(attach, "type", None)
    value = getattr(raw, "value", raw)
    return str(value or "").strip().upper()


def message_has_attachments(message: object) -> bool:
    """Есть ли у сообщения вложения, которые правка текста снимет.

    CONTROL пропускаем: это служебная пометка, не файл.

    Args:
        message: Сообщение из ``get_message``.

    Returns:
        True, если править текст через ``edit_message`` нельзя.
    """
    for attach in list(getattr(message, "attaches", None) or []):
        if _attach_type(attach) in _SKIP_TYPES:
            continue
        return True
    return False
