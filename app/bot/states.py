"""Шаги диалога. Хранятся в памяти процесса: после рестарта человек начинает заново."""

from aiogram.fsm.state import State, StatesGroup


class LinkingStates(StatesGroup):
    """Привязка номера MAX."""

    phone = State()
    code = State()
    password = State()


class WhitelistStates(StatesGroup):
    """Админ вводит Telegram ID."""

    adding = State()
    removing = State()
