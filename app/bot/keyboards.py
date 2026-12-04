"""Кнопки администратора и открытия Mini App."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.bot.links import fullscreen_direct_link


def app_open_keyboard(
    page_url: str,
    username: str | None,
    main_mini_app: bool,
) -> InlineKeyboardMarkup:
    """Кнопки команды /app.

    Первая кнопка — web_app с прямым HTTPS. Вторая, обычная ссылка t.me,
    добавляется только когда основное Mini App уже настроено.

    Args:
        page_url: TELEGRAM_WEB_APP_URL.
        username: username бота без собаки.
        main_mini_app: Значение TELEGRAM_MAIN_MINI_APP.

    Returns:
        Клавиатура под сообщением.
    """
    rows = [
        [
            InlineKeyboardButton(
                text="Открыть чаты",
                web_app=WebAppInfo(url=page_url.strip()),
            )
        ]
    ]
    if main_mini_app:
        link = fullscreen_direct_link(username)
        if link:
            rows.append([InlineKeyboardButton(text="На весь экран", url=link)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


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
