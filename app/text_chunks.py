"""Нарезка длинного текста под лимиты Telegram."""


def split_text(text: str, limit: int) -> list[str]:
    """Режет текст на куски не длиннее limit.

    Args:
        text: Исходный текст.
        limit: Максимум символов в куске.

    Returns:
        Список кусков. Пустой текст даёт пустой список.
    """
    if limit <= 0:
        raise ValueError("limit must be positive")
    if not text:
        return []
    return [text[index : index + limit] for index in range(0, len(text), limit)]
