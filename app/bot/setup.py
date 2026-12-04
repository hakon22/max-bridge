"""Сборка диспетчера и меню команд."""

from aiogram import Bot, Dispatcher, F, Router
from aiogram.enums import ChatType
from aiogram.types import BotCommand, BotCommandScopeChat, MenuButtonWebApp, WebAppInfo

from app.bot.handlers import GroupHandlers, PrivateHandlers
from app.bot.links import fullscreen_launch_url
from app.bot.middlewares import WhitelistMiddleware
from app.config import Settings
from app.context import AppContext
from app.logging import log


def register_handlers(dispatcher: Dispatcher, context: AppContext) -> None:
    """Подключает белый список и оба роутера.

    Args:
        dispatcher: Диспетчер aiogram.
        context: Общие объекты.
    """
    dispatcher.update.middleware(WhitelistMiddleware(context))

    private_router = _router(ChatType.PRIVATE)
    PrivateHandlers(context).register(private_router)

    group_router = _router(ChatType.SUPERGROUP)
    GroupHandlers(context).register(group_router)

    dispatcher.include_router(private_router)
    dispatcher.include_router(group_router)


def _router(chat_type: ChatType):
    """Роутер, который смотрит только один тип чата.

    Args:
        chat_type: PRIVATE или SUPERGROUP.

    Returns:
        Роутер с фильтрами на сообщения и правки.
    """
    router = Router()
    router.message.filter(F.chat.type == chat_type)
    router.edited_message.filter(F.chat.type == chat_type)
    router.my_chat_member.filter(F.chat.type == chat_type)
    return router


def user_commands() -> list[BotCommand]:
    """Команды, которые видны всем из белого списка.

    Returns:
        Меню личного чата.
    """
    return [
        BotCommand(command="start", description="Старт"),
        BotCommand(command="app", description="Открыть чаты"),
        BotCommand(command="link", description="Привязать MAX"),
        BotCommand(command="new", description="Диалог по номеру"),
        BotCommand(command="unlink", description="Отвязать MAX"),
        BotCommand(command="status", description="Статус"),
        BotCommand(command="cancel", description="Отменить шаг"),
    ]


async def setup_bot_commands(
    bot: Bot,
    settings: Settings,
    username: str | None = None,
) -> None:
    """Ставит меню команд и, если задан URL, кнопку Mini App.

    Args:
        bot: Бот.
        settings: Администратор и необязательный URL Mini App.
        username: username бота. С ним кнопка открывает t.me в режиме fullscreen.
    """
    common = user_commands()
    await bot.set_my_commands(common)
    await bot.set_my_commands(
        [
            *common,
            BotCommand(command="whitelist", description="Белый список"),
            BotCommand(command="allow", description="Добавить Telegram ID"),
            BotCommand(command="deny", description="Убрать Telegram ID"),
        ],
        scope=BotCommandScopeChat(chat_id=settings.telegram_admin_id),
    )
    url = settings.telegram_web_app_url.strip()
    if not url:
        return
    try:
        await bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(
                text="Чаты",
                web_app=WebAppInfo(url=fullscreen_launch_url(url, username)),
            ),
        )
    except Exception as error:
        log.warning("BotCommands", "кнопка Mini App не поставилась", error)
