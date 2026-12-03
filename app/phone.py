"""Телефон в том виде, в каком его ждёт PyMax: плюс и цифры."""

import re


def normalize_phone(raw_value: str) -> str | None:
    """Приводит ввод к номеру +<цифры>.

    Российские номера можно прислать как 8999..., 7999... или 999... —
    получится +7999.... Явный международный номер с плюсом остаётся как есть.

    Args:
        raw_value: Текст сообщения или номер из контакта Telegram.

    Returns:
        Нормализованный номер или None, если это не телефон.
    """
    digits = re.sub(r"[^\d]", "", raw_value)
    if not digits:
        return None

    has_plus = raw_value.strip().startswith("+")
    if len(digits) == 11 and digits.startswith("8"):
        digits = "7" + digits[1:]
    elif len(digits) == 10:
        digits = "7" + digits
    elif len(digits) == 11 and digits.startswith("7"):
        pass
    elif has_plus and 11 <= len(digits) <= 15:
        return f"+{digits}"
    else:
        return None

    if not 11 <= len(digits) <= 15:
        return None
    return f"+{digits}"


def mask_phone(phone: str) -> str:
    """Прячет середину номера для лога.

    Args:
        phone: Уже нормализованный номер.

    Returns:
        Короткий номер, по которому нельзя восстановить исходный.
    """
    if len(phone) < 6:
        return "***"
    return f"{phone[:4]}***{phone[-2:]}"


def is_sms_code(raw_value: str) -> bool:
    """Проверяет, что сообщение похоже на код из SMS.

    Args:
        raw_value: Текст сообщения.

    Returns:
        True для 4–8 цифр без посторонних символов.
    """
    return bool(re.fullmatch(r"\d{4,8}", raw_value.strip()))
