"""Состояние входа MAX из Mini App. Живёт в памяти процесса."""

import time
from dataclasses import dataclass

from app.phone import mask_phone
from app.webapp.link_step import LinkAuthStep


@dataclass
class SmsMetaInterface:
    """Поля ответа MAX на запрос SMS."""

    code_length: int
    resend_seconds: int


@dataclass
class LinkAuthState:
    """Один незавершённый вход."""

    step: LinkAuthStep
    phone: str | None = None
    phone_masked: str | None = None
    code_length: int = 6
    resend_after: float | None = None
    password_hint: str | None = None
    error: str | None = None
    verifying: bool = False


class LinkAuthTracker:
    """Помнит шаг входа для опроса Mini App и реагирует на события MaxManager."""

    def __init__(self) -> None:
        """Готовит пустое хранилище."""
        self._states: dict[int, LinkAuthState] = {}

    def snapshot(self, telegram_id: int) -> dict:
        """Снимок для GET /status.

        Args:
            telegram_id: Telegram ID.

        Returns:
            step, phoneMasked, codeLength, resendIn, passwordHint, error, verifying.
        """
        state = self._states.get(telegram_id)
        if state is None:
            return {
                "step": LinkAuthStep.IDLE.value,
                "phoneMasked": None,
                "codeLength": 6,
                "resendIn": 0,
                "passwordHint": None,
                "error": None,
                "verifying": False,
            }
        resend_in = 0
        if state.resend_after is not None:
            resend_in = max(0, int(state.resend_after - time.time()))
        return {
            "step": state.step.value,
            "phoneMasked": state.phone_masked,
            "codeLength": state.code_length,
            "resendIn": resend_in,
            "passwordHint": state.password_hint,
            "error": state.error,
            "verifying": state.verifying,
        }

    def begin_code(self, telegram_id: int, phone: str, meta: SmsMetaInterface | None) -> None:
        """SMS запрошена, ждём код.

        Args:
            telegram_id: Кто входит.
            phone: Нормализованный номер.
            meta: Ответ AUTH_REQUEST или None.
        """
        length = meta.code_length if meta is not None else 6
        resend = meta.resend_seconds if meta is not None else 60
        self._states[telegram_id] = LinkAuthState(
            step=LinkAuthStep.CODE,
            phone=phone,
            phone_masked=mask_phone(phone),
            code_length=length,
            resend_after=time.time() + resend,
        )

    def set_verifying(self, telegram_id: int) -> None:
        """Код или пароль отправлены в PyMax.

        Args:
            telegram_id: Кто входит.
        """
        state = self._states.get(telegram_id)
        if state is None:
            return
        state.verifying = True
        state.error = None

    def clear(self, telegram_id: int) -> None:
        """Сбрасывает состояние.

        Args:
            telegram_id: Кто входил.
        """
        self._states.pop(telegram_id, None)

    def fail(self, telegram_id: int, detail: str) -> None:
        """Запоминает ошибку и возвращает на ввод.

        Args:
            telegram_id: Кто входил.
            detail: Код ошибки для клиента.
        """
        state = self._states.get(telegram_id)
        if state is None:
            self._states[telegram_id] = LinkAuthState(step=LinkAuthStep.IDLE, error=detail)
            return
        state.verifying = False
        state.error = detail
        if detail in {"expired_code", "auth_failed", "need_2fa_app", "flood_wait"}:
            state.step = LinkAuthStep.IDLE
            state.phone = None
            state.phone_masked = None
        elif detail == "wrong_code":
            state.step = LinkAuthStep.CODE
        elif detail in {"wrong_password", "too_many_attempts"}:
            state.step = LinkAuthStep.PASSWORD

    async def password_required(self, telegram_id: int, hint: str | None) -> None:
        """MAX попросил пароль 2FA.

        Args:
            telegram_id: Кому.
            hint: Подсказка MAX.
        """
        state = self._states.get(telegram_id)
        if state is None:
            state = LinkAuthState(step=LinkAuthStep.PASSWORD)
            self._states[telegram_id] = state
        state.step = LinkAuthStep.PASSWORD
        state.password_hint = hint
        state.verifying = False
        state.error = None

    async def link_succeeded(self, telegram_id: int, phone: str, forum_bound: bool) -> None:
        """Вход прошёл.

        Args:
            telegram_id: Кому.
            phone: Номер.
            forum_bound: Не используется в Mini App.
        """
        del phone, forum_bound
        self.clear(telegram_id)

    async def link_failed(self, telegram_id: int) -> None:
        """Код или пароль не подошли.

        Args:
            telegram_id: Кому.
        """
        state = self._states.get(telegram_id)
        if state is not None and state.error:
            state.verifying = False
            return
        self.fail(telegram_id, "auth_failed")

    async def code_wait_expired(self, telegram_id: int) -> None:
        """Код не прислали вовремя.

        Args:
            telegram_id: Кому.
        """
        self.fail(telegram_id, "expired_code")

    async def two_factor_required(self, telegram_id: int) -> None:
        """MAX не пускает без пароля в приложении.

        Args:
            telegram_id: Кому.
        """
        self.fail(telegram_id, "need_2fa_app")

    async def history_import_started(self, telegram_id: int) -> None:
        """Импорт истории — Mini App не показывает.

        Args:
            telegram_id: Кому.
        """
        del telegram_id

    async def history_import_finished(self, telegram_id: int) -> None:
        """Импорт истории закончился.

        Args:
            telegram_id: Кому.
        """
        del telegram_id

    async def session_lost(self, telegram_id: int) -> None:
        """Сессия оборвалась.

        Args:
            telegram_id: Кому.
        """
        self.clear(telegram_id)


def resend_seconds_from_duration(raw: object) -> int:
    """Переводит alt_action_duration MAX в секунды до повторной SMS.

    MAX отдаёт паузу в миллисекундах (около 60000), Mini App ждёт секунды.

    Args:
        raw: alt_action_duration из ответа или None.

    Returns:
        Секунды от 1 до 600, по умолчанию 60.
    """
    if raw is None:
        return 60
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 60
    if value <= 0:
        return 60
    if value >= 1000:
        value = int(round(value / 1000))
    if value <= 0:
        return 60
    if value > 600:
        return 600
    return value


def sms_meta_from_response(response: object) -> SmsMetaInterface:
    """Достаёт длину кода и паузу до повторной отправки.

    Args:
        response: StartAuthResponse PyMax.

    Returns:
        SmsMetaInterface.
    """
    length = int(getattr(response, "code_length", 6) or 6)
    resend = resend_seconds_from_duration(getattr(response, "alt_action_duration", None))
    return SmsMetaInterface(code_length=length, resend_seconds=resend)
