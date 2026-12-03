"""Кнопки администратора."""

from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder


def whitelist_keyboard() -> InlineKeyboardMarkup:
    """Кнопки белого списка.

    Returns:
        Клавиатура под сообщением.
    """
    builder = InlineKeyboardBuilder()
    builder.button(text="Добавить", callback_data="whitelist:add")
    builder.button(text="Удалить", callback_data="whitelist:remove")
    builder.button(text="Список", callback_data="whitelist:list")
    builder.adjust(2, 1)
    return builder.as_markup()


def unlink_keyboard() -> InlineKeyboardMarkup:
    """Подтверждение отвязки MAX.

    Returns:
        Две кнопки.
    """
    builder = InlineKeyboardBuilder()
    builder.button(text="Отвязать", callback_data="unlink:yes")
    builder.button(text="Оставить", callback_data="unlink:no")
    builder.adjust(2)
    return builder.as_markup()
