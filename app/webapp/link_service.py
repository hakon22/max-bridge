"""Вход в MAX из Mini App через тот же MaxManager, что и /link."""

from app.max_runtime.manager import LinkFailure, MaxManager
from app.phone import is_sms_code, mask_phone, normalize_phone
from app.webapp.auth import account_is_linked
from app.webapp.link_step import LinkAuthStep
from app.webapp.link_tracker import LinkAuthTracker, SmsMetaInterface


class LinkServiceError(Exception):
    """Ошибка входа с HTTP-кодом и коротким detail."""

    def __init__(self, status: int, detail: str) -> None:
        """Запоминает ответ.

        Args:
            status: HTTP-код.
            detail: Код для клиента.
        """
        super().__init__(detail)
        self.status = status
        self.detail = detail


class WebAppLinkService:
    """Обёртка над begin_link, submit_code и submit_password."""

    def __init__(
        self,
        repository: object,
        manager: MaxManager,
        tracker: LinkAuthTracker,
    ) -> None:
        """Сохраняет зависимости.

        Args:
            repository: Репозиторий белого списка и аккаунтов.
            manager: Клиенты MAX.
            tracker: Состояние шага для опроса.
        """
        self._repository = repository
        self._manager = manager
        self._tracker = tracker

    async def status(self, telegram_id: int) -> dict:
        """Возвращает привязку и шаг входа.

        Args:
            telegram_id: Telegram ID.

        Returns:
            linked и поля snapshot.
        """
        linked = await account_is_linked(self._repository, telegram_id)
        body = {"linked": linked}
        if not linked:
            body.update(self._tracker.snapshot(telegram_id))
            run = self._manager.pending_link(telegram_id)
            if run is not None and body["step"] == LinkAuthStep.IDLE.value:
                meta = run.sms_meta
                if meta is not None and run.code_provider is not None:
                    if run.code_provider.code_requested.is_set():
                        body["step"] = LinkAuthStep.CODE.value
                        body["phoneMasked"] = mask_phone(run.phone)
                        body["codeLength"] = meta.code_length
        return body

    async def start(self, telegram_id: int, raw_phone: str) -> dict:
        """Запрашивает SMS на номер.

        Args:
            telegram_id: Кто входит.
            raw_phone: Номер из формы.

        Returns:
            step code и маска номера.

        Raises:
            LinkServiceError: Номер, занятость или сбой MAX.
        """
        if await account_is_linked(self._repository, telegram_id):
            raise LinkServiceError(409, "already_linked")
        phone = normalize_phone(raw_phone)
        if phone is None:
            raise LinkServiceError(400, "phone")
        user = await self._repository.get_user_by_telegram_id(telegram_id)
        if user is None:
            raise LinkServiceError(403, "forbidden")
        result = await self._manager.begin_link(telegram_id, user.id, phone)
        if not result.ok:
            failure = result.failure or LinkFailure.AUTH_FAILED
            self._tracker.clear(telegram_id)
            raise LinkServiceError(_start_status(failure), _start_detail(failure))
        run = self._manager.pending_link(telegram_id)
        meta = run.sms_meta if run is not None else None
        if meta is None and run is not None:
            meta = SmsMetaInterface(code_length=6, resend_seconds=60)
        self._tracker.begin_code(telegram_id, phone, meta)
        snap = self._tracker.snapshot(telegram_id)
        return {"step": snap["step"], "phoneMasked": snap["phoneMasked"]}

    def submit_code(self, telegram_id: int, code: str) -> dict:
        """Передаёт SMS-код в PyMax.

        Args:
            telegram_id: Кто вводит код.
            code: Цифры.

        Returns:
            ok.

        Raises:
            LinkServiceError: Формат или не тот шаг.
        """
        text = code.strip()
        if not is_sms_code(text):
            raise LinkServiceError(400, "code_format")
        if not self._manager.submit_code(telegram_id, text):
            raise LinkServiceError(409, "not_waiting_code")
        self._tracker.set_verifying(telegram_id)
        return {"ok": True}

    def submit_password(self, telegram_id: int, password: str) -> dict:
        """Передаёт пароль 2FA.

        Args:
            telegram_id: Кто вводит пароль.
            password: Текст.

        Returns:
            ok.

        Raises:
            LinkServiceError: Пустой пароль или не тот шаг.
        """
        text = password.strip()
        if not text:
            raise LinkServiceError(400, "password_empty")
        if not self._manager.submit_password(telegram_id, text):
            raise LinkServiceError(409, "not_waiting_password")
        self._tracker.set_verifying(telegram_id)
        return {"ok": True}

    async def cancel(self, telegram_id: int) -> dict:
        """Прерывает незавершённый вход.

        Args:
            telegram_id: Кто отменил.

        Returns:
            ok.
        """
        await self._manager.cancel_link(telegram_id)
        self._tracker.clear(telegram_id)
        return {"ok": True}

    async def unlink(self, telegram_id: int) -> dict:
        """Отвязывает MAX.

        Args:
            telegram_id: Кто отвязывает.

        Returns:
            ok.

        Raises:
            LinkServiceError: Не было привязки.
        """
        user = await self._repository.get_user_by_telegram_id(telegram_id)
        if user is None:
            raise LinkServiceError(403, "forbidden")
        removed = await self._manager.unlink(user.id)
        if not removed:
            raise LinkServiceError(404, "not_linked")
        self._tracker.clear(telegram_id)
        return {"ok": True}


def _start_detail(failure: LinkFailure) -> str:
    """Код ошибки для клиента.

    Args:
        failure: Почему begin_link не прошёл.

    Returns:
        Короткая строка.
    """
    if failure is LinkFailure.ALREADY:
        return "already_linked"
    if failure is LinkFailure.PHONE_TAKEN:
        return "phone_taken"
    if failure is LinkFailure.TIMEOUT:
        return "sms_timeout"
    return "auth_failed"


def _start_status(failure: LinkFailure) -> int:
    """HTTP-код для begin_link.

    Args:
        failure: Почему не начался вход.

    Returns:
        Число статуса.
    """
    if failure is LinkFailure.ALREADY:
        return 409
    if failure is LinkFailure.PHONE_TAKEN:
        return 409
    if failure is LinkFailure.TIMEOUT:
        return 504
    return 502
