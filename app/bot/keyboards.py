"""Кнопки администратора и открытия Mini App."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.bot.links import fullscreen_direct_link


def app_open_keyboard(page_url: str, username: str | None) -> InlineKeyboardMarkup:
    """Кнопка команды /app.

    Обычная ссылка t.me открывает приложение на весь экран.
    Прямой HTTPS остаётся, только если имени бота нет: в web_app другая ссылка не принимается.

    Args:
        page_url: TELEGRAM_WEB_APP_URL.
        username: username бота без собаки.

    Returns:
        Клавиатура под сообщением.
    """
    link = fullscreen_direct_link(username)
    if link:
        button = InlineKeyboardButton(text="Открыть чаты", url=link)
    else:
        button = InlineKeyboardButton(
            text="Открыть чаты",
            web_app=WebAppInfo(url=page_url.strip()),
        )
    return InlineKeyboardMarkup(inline_keyboard=[[button]])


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
