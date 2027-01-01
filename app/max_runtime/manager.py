"""Жизненный цикл клиентов MAX: вход по SMS, подъём сессии после рестарта, остановка."""

import app.webapp.pymax_compat  # noqa: F401

import asyncio
import contextlib
from collections import deque
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from pymax import Client, ExtraConfig
from pymax.auth import SmsAuthFlow

from app.config import Settings
from app.constants import LOGIN_REQUEST_TIMEOUT_SECONDS
from app.crypto import SessionCipher
from app.delivery import Bridge
from app.logging import log
from app.max_runtime.login_flow import auth_request_details, login_failure_kind
from app.max_runtime.providers import BotPasswordProvider, BotSmsCodeProvider, RefusingCodeProvider
from app.max_runtime.reply_wire import install_reply_wire, log_inbound_reply, message_from_notice
from app.max_runtime.store import DatabaseSessionStore, RepositorySessionBlob
from app.models import MaxAccount
from app.phone import mask_phone
from app.repository import PhoneAlreadyLinkedError, Repository


class MaxConnectionPhase(StrEnum):
    """Где сейчас клиент MAX относительно сокета."""

    STARTING = "starting"
    CONNECTED = "connected"
    RECONNECTING = "reconnecting"
    BACKING_OFF = "backing_off"
    STOPPED = "stopped"


class LinkFailure(StrEnum):
    """Почему привязка не началась."""

    ALREADY = "ALREADY"
    PHONE_TAKEN = "PHONE_TAKEN"
    AUTH_FAILED = "AUTH_FAILED"
    TIMEOUT = "TIMEOUT"


@dataclass(frozen=True)
class LinkStart:
    """Результат попытки запросить SMS."""

    ok: bool
    failure: LinkFailure | None = None


class LoginEvents(Protocol):
    """Что менеджер сообщает человеку, когда вход идёт без его текущего сообщения."""

    async def password_required(self, telegram_id: int, hint: str | None) -> None:
        """MAX попросил пароль двухфакторной защиты.

        Args:
            telegram_id: Куда писать.
            hint: Подсказка пароля или None.
        """
        ...

    async def link_succeeded(self, telegram_id: int, phone: str, forum_bound: bool) -> None:
        """Вход прошёл.

        Args:
            telegram_id: Куда писать.
            phone: Номер, который привязали.
            forum_bound: Есть ли уже форум-группа.
        """
        ...

    async def link_failed(self, telegram_id: int) -> None:
        """Код или пароль не подошли, либо SMS не завершилась.

        Args:
            telegram_id: Куда писать.
        """
        ...

    async def code_wait_expired(self, telegram_id: int) -> None:
        """Человек не прислал код или пароль, пока MAX ждал.

        Args:
            telegram_id: Куда писать.
        """
        ...

    async def two_factor_required(self, telegram_id: int) -> None:
        """MAX не пускает без пароля, который включают в официальном приложении.

        Args:
            telegram_id: Куда писать.
        """
        ...

    async def history_import_started(self, telegram_id: int) -> None:
        """Началась выгрузка последних сообщений.

        Args:
            telegram_id: Куда писать.
        """
        ...

    async def history_import_finished(self, telegram_id: int) -> None:
        """Выгрузка последних сообщений закончилась.

        Args:
            telegram_id: Куда писать.
        """
        ...

    async def session_lost(self, telegram_id: int) -> None:
        """Рабочая сессия оборвалась и сама не восстановилась.

        Args:
            telegram_id: Куда писать.
        """
        ...


@dataclass
class AccountRun:
    """Один запущенный клиент."""

    account_id: int
    user_id: int
    telegram_id: int
    phone: str
    client: Client
    task: asyncio.Task | None
    lock: asyncio.Lock
    ready: asyncio.Event
    announce_link: bool
    code_provider: BotSmsCodeProvider | None
    password_provider: BotPasswordProvider | None
    sms_meta: object | None = None
    alive: bool = False
    stopping: bool = False
    session_established: bool = False
    max_phase: MaxConnectionPhase = MaxConnectionPhase.STARTING
    max_request_sem: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(4))


class MaxManager:
    """Держит по клиенту на аккаунт и не даёт им мешать друг другу."""

    def __init__(
        self,
        repository: Repository,
        settings: Settings,
        bridge: Bridge,
        cipher: SessionCipher,
        events: LoginEvents,
    ) -> None:
        """Сохраняет зависимости. Клиенты появляются в begin_link и restore_all.

        Args:
            repository: База.
            settings: Уровень логов и каталог.
            bridge: Куда отдавать сообщения.
            cipher: Шифр сессий.
            events: Сообщения человеку о ходе входа.
        """
        self._repository = repository
        self._settings = settings
        self._bridge = bridge
        self._cipher = cipher
        self._events = events
        self._runs: dict[int, AccountRun] = {}
        self._webapp = None
        self._link_tracker = None
        self._live_seen: deque[tuple[int, int]] = deque(maxlen=200)
        self._tag = "MaxManager"
        install_reply_wire()

    def attach_link_tracker(self, tracker: object) -> None:
        """Подключает трекер шага входа Mini App.

        Args:
            tracker: LinkAuthTracker с методом fail.
        """
        self._link_tracker = tracker

    def pending_link(self, telegram_id: int) -> AccountRun | None:
        """Незавершённый вход этого человека.

        Args:
            telegram_id: Telegram ID.

        Returns:
            Прогон или None, если входа нет или сессия уже живая.
        """
        run = self._find(telegram_id)
        if run is None or run.alive or run.stopping:
            return None
        return run

    def attach_webapp(self, webapp: object) -> None:
        """Подключает Mini App. События, которые уже слушаются, начнут туда дублироваться.

        Args:
            webapp: Сервис Mini App: сообщения, правки, presence, набор текста.
        """
        self._webapp = webapp

    def ready_run(self, telegram_id: int) -> AccountRun | None:
        """Живой клиент этого человека.

        Args:
            telegram_id: Telegram ID.

        Returns:
            Прогон или None, если MAX не подключён.
        """
        run = self._find(telegram_id)
        if run is None or not run.alive or run.stopping:
            return None
        return run

    def run_for_send(self, telegram_id: int) -> AccountRun | None:
        """Прогон для отправки: сессия может ещё переподключаться.

        Args:
            telegram_id: Telegram ID.

        Returns:
            Прогон или None, если клиента нет или его останавливают.
        """
        run = self._find(telegram_id)
        if run is None or run.stopping:
            return None
        return run

    def run_for_account(self, account_id: int) -> AccountRun | None:
        """Живой клиент этого аккаунта MAX.

        Args:
            account_id: max_account.id.

        Returns:
            Прогон или None, если сессия не на связи.
        """
        run = self._runs.get(account_id)
        if run is None or not run.alive or run.stopping:
            return None
        return run

    def connection_health(self) -> dict[str, int]:
        """Сводка сокетов MAX для /api/health без идентификаторов аккаунтов.

        Returns:
            Число подключённых и всего активных прогонов.
        """
        from app.max_runtime.max_resilience import client_connection_ready

        total = 0
        connected = 0
        for run in self._runs.values():
            if run.stopping:
                continue
            total += 1
            if client_connection_ready(run.client):
                connected += 1
        return {"connected": connected, "total": total}

    def alive_runs(self) -> list[AccountRun]:
        """Клиенты, которые сейчас на связи.

        Returns:
            Прогоны, которые Mini App может опрашивать.
        """
        return [run for run in self._runs.values() if run.alive and not run.stopping]

    async def restore_all(self) -> None:
        """Поднимает активные сессии. Недописанный вход после рестарта выбрасывает."""
        forgotten = await self._repository.delete_pending_accounts()
        if forgotten:
            log.info(self._tag, "сбросил незавершённые привязки", f"count={forgotten}")
        for account in await self._repository.list_accounts_to_restore():
            user = await self._repository.get_user_by_id(account.user_id)
            if user is None or user.deleted is not None:
                continue
            self._start(account, user.telegram_id, announce_link=False)

    async def begin_link(self, telegram_id: int, user_id: int, phone: str) -> LinkStart:
        """Запрашивает SMS и ждёт, пока MAX спросит код.

        Args:
            telegram_id: Кто привязывает.
            user_id: telegram_user.id.
            phone: Уже нормализованный номер.

        Returns:
            ok, если боту пора спросить код.
        """
        existing = await self._repository.get_max_account_by_user_id(user_id)
        if existing is not None and existing.status.value == "ACTIVE":
            return LinkStart(False, LinkFailure.ALREADY)
        if existing is not None:
            await self.unlink(user_id)

        try:
            account = await self._repository.create_max_account(user_id, phone)
        except PhoneAlreadyLinkedError:
            return LinkStart(False, LinkFailure.PHONE_TAKEN)

        run = self._start(account, telegram_id, announce_link=True)
        if run.code_provider is None or run.task is None:
            await self._stop(run, delete_account=True)
            return LinkStart(False, LinkFailure.AUTH_FAILED)
        code_wait = asyncio.create_task(run.code_provider.code_requested.wait())
        done, _pending = await asyncio.wait(
            {code_wait, run.task},
            timeout=LOGIN_REQUEST_TIMEOUT_SECONDS,
            return_when=asyncio.FIRST_COMPLETED,
        )
        if not run.code_provider.code_requested.is_set():
            code_wait.cancel()
            log.warning(self._tag, "SMS не запрошена", mask_phone(phone))
            await self._stop(run, delete_account=True)
            if run.task in done:
                return LinkStart(False, LinkFailure.AUTH_FAILED)
            return LinkStart(False, LinkFailure.TIMEOUT)

        self._watch(run)
        log.info(self._tag, "ждём код из SMS", mask_phone(phone))
        return LinkStart(True)

    def submit_code(self, telegram_id: int, code: str) -> bool:
        """Отдаёт SMS-код висящему входу.

        Args:
            telegram_id: Кто прислал код.
            code: Цифры.

        Returns:
            False, если код сейчас не ждут.
        """
        run = self._find(telegram_id)
        if run is None or run.code_provider is None:
            return False
        return run.code_provider.submit(code)

    def submit_password(self, telegram_id: int, password: str) -> bool:
        """Отдаёт пароль 2FA.

        Args:
            telegram_id: Кто прислал пароль.
            password: Текст сообщения.

        Returns:
            False, если пароль сейчас не ждут.
        """
        run = self._find(telegram_id)
        if run is None or run.password_provider is None:
            return False
        return run.password_provider.submit(password)

    async def cancel_link(self, telegram_id: int) -> None:
        """Прерывает вход, если он ещё не стал рабочей сессией.

        Args:
            telegram_id: Кто отменил.
        """
        run = self._find(telegram_id)
        if run is None or run.alive:
            return
        await self._stop(run, delete_account=True)

    async def unlink(self, user_id: int) -> bool:
        """Останавливает клиент, удаляет темы форума и стирает аккаунт MAX.

        Темы удаляются до каскада в базе: после него id тем уже негде взять.
        Курсоры и строки чатов уходят вместе с аккаунтом.

        Args:
            user_id: telegram_user.id.

        Returns:
            False, если привязки не было.
        """
        account = await self._repository.get_max_account_by_user_id(user_id)
        if account is None:
            return False
        await self._drop_account_topics(user_id, account.id)
        run = self._runs.get(account.id)
        if run is not None:
            await self._stop(run, delete_account=True)
        else:
            await self._repository.delete_max_account(account.id)
        log.info(self._tag, "аккаунт MAX отвязан", f"user={user_id}")
        return True

    async def _drop_account_topics(self, user_id: int, account_id: int) -> None:
        """Удаляет темы этого аккаунта в его форум-группе.

        Args:
            user_id: telegram_user.id.
            account_id: max_account.id.
        """
        if self._bridge is None:
            return
        user = await self._repository.get_user_by_id(user_id)
        if user is None or user.forum_chat_id is None:
            return
        chats = await self._repository.list_account_chats(account_id)
        await self._bridge.remove_forum_topics(user.forum_chat_id, chats)

    async def sync_account(self, account_id: int) -> None:
        """Ещё раз синхронизирует уже вошедший аккаунт.

        Так после /bind чаты без темы получают последние сообщения.

        Args:
            account_id: max_account.id.
        """
        run = self.run_for(account_id)
        if run is None:
            return
        async with run.lock:
            await self._bridge.catch_up(
                run.account_id,
                run.client,
                _HistoryNotice(self._events, run.telegram_id),
            )

    def run_for(self, account_id: int) -> AccountRun | None:
        """Живой клиент аккаунта, если он уже вошёл.

        Args:
            account_id: max_account.id.

        Returns:
            Прогон или None.
        """
        run = self._runs.get(account_id)
        if run is None or not run.alive:
            return None
        return run

    def account_run_for_send(self, account_id: int) -> AccountRun | None:
        """Прогон аккаунта для отправки, даже пока сокет поднимается.

        Args:
            account_id: max_account.id.

        Returns:
            Прогон или None, если клиента нет или его останавливают.
        """
        run = self._runs.get(account_id)
        if run is None or run.stopping:
            return None
        return run

    async def stop_all(self) -> None:
        """Гасит всех клиентов при остановке процесса."""
        runs = list(self._runs.values())
        for run in runs:
            run.stopping = True
            if run.task is not None and not run.task.done():
                run.task.cancel()
        pending = [run.task for run in runs if run.task is not None]
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        self._runs.clear()

    def _start(self, account: MaxAccount, telegram_id: int, announce_link: bool) -> AccountRun:
        """Создаёт клиент и ставит его крутиться в фоне.

        Args:
            account: Строка max_account.
            telegram_id: Кому писать о сбоях.
            announce_link: Сообщить об успешном входе. Для рестарта — нет.

        Returns:
            Прогон, уже лежащий в self._runs.
        """
        code_provider: BotSmsCodeProvider | None
        password_provider: BotPasswordProvider | None
        run_holder: list[AccountRun] = []
        if announce_link:
            code_provider = BotSmsCodeProvider()

            async def ask_password(hint: str | None) -> None:
                await self._events.password_required(telegram_id, hint)

            password_provider = BotPasswordProvider(ask_password)

            def on_start_auth(response: object) -> None:
                from app.webapp.link_tracker import sms_meta_from_response

                if not run_holder:
                    return
                run_holder[0].sms_meta = sms_meta_from_response(response)

            auth_flow: SmsAuthFlow = LoggingSmsAuthFlow(
                code_provider,
                password_provider,
                on_start_auth=on_start_auth,
            )
        else:
            code_provider = None
            password_provider = None
            refusing = RefusingCodeProvider()
            auth_flow = SmsAuthFlow(refusing, refusing)

        store = DatabaseSessionStore(
            account.id,
            RepositorySessionBlob(self._repository, account.id),
            self._cipher,
        )
        client = Client(
            phone=account.phone,
            session_name=f"account-{account.id}.db",
            work_dir=self._settings.media_cache_dir,
            extra_config=ExtraConfig(
                store=store,
                relogin=False,
                reconnect=True,
                reconnect_delay=1.0,
                telemetry=True,
                log_level=self._settings.log_level.upper(),
                password_max_attempts=3,
            ),
            auth_flow=auth_flow,
        )
        run = AccountRun(
            account_id=account.id,
            user_id=account.user_id,
            telegram_id=telegram_id,
            phone=account.phone,
            client=client,
            task=None,
            lock=asyncio.Lock(),
            ready=asyncio.Event(),
            announce_link=announce_link,
            code_provider=code_provider,
            password_provider=password_provider,
        )
        run.client._bridge_run = run  # noqa: SLF001 — семафор и ожидание сессии в invoke
        self._bind(run)
        run_holder.append(run)
        run.task = asyncio.create_task(self._run_client(run), name=f"max-{account.id}")
        self._runs[account.id] = run
        if not announce_link:
            self._watch(run)
        return run

    def _bind(self, run: AccountRun) -> None:
        """Вешает обработчики PyMax до start.

        Args:
            run: Прогон, чей клиент ещё не запущен.
        """
        client = run.client

        def on_disconnect(exc: Exception | None, reconnect: bool, delay: float) -> None:
            run.max_phase = (
                MaxConnectionPhase.RECONNECTING if reconnect else MaxConnectionPhase.STOPPED
            )
            log.warning(
                self._tag,
                "MAX отключён",
                f"account={run.account_id}",
                f"reconnect={reconnect}",
                f"delay={delay}",
                exc,
            )

        client.on_disconnect()(on_disconnect)

        async def on_start(started: Client) -> None:
            app = getattr(started, "_app", None)
            if app is not None:
                app._bridge_run = run  # noqa: SLF001
            await self._on_started(run, started)

        async def on_message(message, started: Client) -> None:
            self._remember_live(message)
            await self._guard(run, lambda: self._forward_message(run, started, message))

        async def on_edit(message, started: Client) -> None:
            await self._guard(run, lambda: self._forward_edit(run, started, message))

        async def on_delete(event, started: Client) -> None:
            del started
            await self._guard(run, lambda: self._forward_delete(run, event))

        async def on_read(event, started: Client) -> None:
            del started
            await self._guard(run, lambda: self._tell_webapp("on_read", run, event))

        async def on_chat(chat, started: Client) -> None:
            await self._guard(run, lambda: self._tell_webapp("on_chat", run, started, chat))

        async def on_presence(event, started: Client) -> None:
            del started
            await self._guard(run, lambda: self._tell_webapp("on_presence", run, event))

        async def on_typing(event, started: Client) -> None:
            del started
            await self._guard(run, lambda: self._tell_webapp("on_typing", run, event))

        async def on_reaction(event, started: Client) -> None:
            del started
            await self._guard(run, lambda: self._tell_webapp("on_reaction_update", run, event))

        async def on_raw(frame, started: Client) -> None:
            log_inbound_reply(frame)
            notice = message_from_notice(frame)
            if notice is not None and not self._remembered_live(notice):
                self._remember_live(notice)
                log.info(
                    self._tag,
                    "событие",
                    "path=raw",
                    f"chat={getattr(notice, 'chat_id', None)}",
                    f"max_message={getattr(notice, 'id', None)}",
                )
                await self._guard(run, lambda: self._forward_message(run, started, notice))
                return
            if notice is None and _opcode(frame) == 128:
                log.info(self._tag, "событие", "decision=skipped", "reason=unparsed", "opcode=128")
            await self._guard(run, lambda: self._tell_webapp("on_raw", run, started, frame))

        client.on_start()(on_start)
        client.on_message()(on_message)
        client.on_message_edit()(on_edit)
        client.on_message_delete()(on_delete)
        client.on_message_read()(on_read)
        client.on_chat_update()(on_chat)
        client.on_presence()(on_presence)
        client.on_typing()(on_typing)
        client.on_reaction_update()(on_reaction)
        client.on_raw()(on_raw)

    def _remember_live(self, message: object) -> None:
        """Помечает id, который уже отдан в форум типизированным событием.

        Args:
            message: Сообщение MAX.
        """
        key = _live_key(message)
        if key is None or key in self._live_seen:
            return
        self._live_seen.append(key)

    def _remembered_live(self, message: object) -> bool:
        """Этот id уже обработан в текущем кадре.

        Args:
            message: Сообщение из сырого кадра.

        Returns:
            True, если ``on_message`` его уже взял.
        """
        key = _live_key(message)
        return key is not None and key in self._live_seen

    async def _forward_message(self, run: AccountRun, client: Client, message: object) -> None:
        """Сначала форум, потом Mini App. Сбой одного не глушит второй.

        Args:
            run: Прогон.
            client: Клиент.
            message: Сообщение MAX.
        """
        try:
            await self._bridge.forward_max_message(run.account_id, client, message)
        except Exception as error:
            log.error(self._tag, "сообщение не дошло до Telegram", error)
        await self._tell_webapp("on_message", run, client, message)

    async def _forward_edit(self, run: AccountRun, client: Client, message: object) -> None:
        """Правка в форум и в Mini App.

        Args:
            run: Прогон.
            client: Клиент.
            message: Новый текст.
        """
        try:
            await self._bridge.forward_max_edit(run.account_id, client, message)
        except Exception as error:
            log.error(self._tag, "правка не дошла до Telegram", error)
        await self._tell_webapp("on_edit", run, client, message)

    async def _forward_delete(self, run: AccountRun, event: object) -> None:
        """Удаление в форум и в Mini App.

        Args:
            run: Прогон.
            event: Событие удаления.
        """
        try:
            await self._bridge.forward_max_delete(
                run.account_id,
                event.chat_id,
                list(event.message_ids),
            )
        except Exception as error:
            log.error(self._tag, "удаление не дошло до Telegram", error)
        await self._tell_webapp("on_delete", run, event)

    async def _tell_webapp(self, name: str, *args: object) -> None:
        """Зовёт Mini App, если она подключена. Ошибка остаётся в логе.

        Args:
            name: Имя метода сервиса.
            args: Аргументы, первым обычно идёт прогон.
        """
        webapp = self._webapp
        if webapp is None:
            return
        method = getattr(webapp, name, None)
        if method is None:
            return
        try:
            await method(*args)
        except Exception as error:
            log.error(self._tag, "Mini App не приняла событие", name, error)

    async def _on_started(self, run: AccountRun, client: Client) -> None:
        """После входа помечает аккаунт и догоняет пропущенное.

        Args:
            run: Текущий прогон.
            client: Клиент, у которого уже есть me.
        """
        try:
            async with run.lock:
                profile = client.me.contact if client.me is not None else None
                display_name = None
                max_user_id = None
                if profile is not None:
                    max_user_id = profile.id
                    display_name = profile.names[0].name if profile.names else None
                await self._repository.activate_max_account(
                    run.account_id,
                    max_user_id,
                    display_name,
                )
                await self._bridge.catch_up(
                    run.account_id,
                    client,
                    _HistoryNotice(self._events, run.telegram_id),
                )
            run.alive = True
            run.session_established = True
            run.max_phase = MaxConnectionPhase.CONNECTED
            log.info(self._tag, "MAX подключён", f"account={run.account_id}")
            if run.announce_link:
                user = await self._repository.get_user_by_id(run.user_id)
                forum_bound = bool(user and user.forum_chat_id)
                try:
                    await self._events.link_succeeded(run.telegram_id, run.phone, forum_bound)
                except Exception as error:
                    log.error(self._tag, "не смог сообщить об успешном входе", error)
                else:
                    run.announce_link = False
        except Exception as error:
            log.error(self._tag, "вход в MAX сорвался после соединения", error)
            raise
        finally:
            run.ready.set()

    async def _guard(self, run: AccountRun, factory) -> None:
        """Ждёт окончания входа и обрабатывает событие под замком аккаунта.

        Args:
            run: Чей клиент.
            factory: Корутина с работой.
        """
        await run.ready.wait()
        if not run.alive:
            return
        async with run.lock:
            await factory()

    async def _run_client(self, run: AccountRun) -> None:
        """Крутит client.start и перезапускает сессию после неожиданного выхода.

        Args:
            run: Прогон.
        """
        backoff = 1.0
        while not run.stopping:
            run.max_phase = MaxConnectionPhase.STARTING
            try:
                await run.client.start()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                log.error(
                    self._tag,
                    "клиент MAX завершился с ошибкой",
                    f"account={run.account_id}",
                    error,
                )
            else:
                if run.session_established and not run.stopping:
                    log.warning(
                        self._tag,
                        "client.start завершился без активного сокета",
                        f"account={run.account_id}",
                    )
            finally:
                with contextlib.suppress(Exception):
                    await run.client.close()

            if run.stopping:
                break
            if not run.session_established:
                break

            run.alive = False
            run.max_phase = MaxConnectionPhase.BACKING_OFF
            run.ready.clear()
            log.info(
                self._tag,
                "перезапуск MAX",
                f"account={run.account_id}",
                f"delay={backoff:.0f}s",
            )
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2.0, 60.0)
            self._reset_client_transport(run)

        run.max_phase = MaxConnectionPhase.STOPPED

    def _reset_client_transport(self, run: AccountRun) -> None:
        """Новый transport после падения client.start, handlers сохраняются.

        Args:
            run: Прогон с тем же Client.
        """
        reset = getattr(run.client, "_reset_connection", None)
        if reset is not None:
            reset()
        run.client._bridge_run = run  # noqa: SLF001
        app = getattr(run.client, "_app", None)
        if app is not None:
            app._bridge_run = run  # noqa: SLF001

    def _watch(self, run: AccountRun) -> None:
        """Следит, не умер ли клиент, и пишет человеку, если это не наша остановка.

        Args:
            run: Прогон.
        """

        async def watch() -> None:
            if run.task is None:
                return
            kind = "other"
            caught: BaseException | None = None
            try:
                await run.task
            except asyncio.CancelledError:
                return
            except Exception as error:
                caught = error
                kind = login_failure_kind(error)
                if kind == "timeout":
                    log.warning(
                        self._tag,
                        "время ожидания кода истекло",
                        f"account={run.account_id}",
                    )
                elif kind == "no2fa":
                    log.warning(
                        self._tag,
                        "вход ограничен, нужна двухфакторная защита",
                        f"account={run.account_id}",
                    )
                else:
                    log.error(
                        self._tag,
                        "клиент MAX остановился",
                        f"account={run.account_id}",
                        error,
                    )
            if run.stopping:
                return
            self._runs.pop(run.account_id, None)
            try:
                await self._report_stop(run, kind, caught=caught if kind == "other" else None)
            except Exception as error:
                log.error(self._tag, "не смог сообщить о сбое сессии", error)

        asyncio.create_task(watch(), name=f"max-watch-{run.account_id}")

    async def _stop(self, run: AccountRun, delete_account: bool) -> None:
        """Останавливает клиент и по желанию удаляет строку.

        Args:
            run: Что остановить.
            delete_account: Стереть max_account.
        """
        run.stopping = True
        if run.task is not None and not run.task.done():
            run.task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await run.task
        self._runs.pop(run.account_id, None)
        if delete_account:
            await self._repository.delete_max_account(run.account_id)

    def _note_login_error(self, run: AccountRun, caught: BaseException | None) -> None:
        """Сохраняет код ошибки для Mini App.

        Args:
            run: Прогон входа.
            caught: Исключение PyMax или None.
        """
        tracker = self._link_tracker
        if tracker is None or not run.announce_link:
            return
        from app.webapp.link_errors import login_error_detail

        detail = login_error_detail(caught) if caught is not None else "auth_failed"
        fail = getattr(tracker, "fail", None)
        if fail is not None:
            fail(run.telegram_id, detail)

    def _find(self, telegram_id: int) -> AccountRun | None:
        """Ищет прогон человека.

        Args:
            telegram_id: Telegram ID.

        Returns:
            Прогон или None.
        """
        for run in self._runs.values():
            if run.telegram_id == telegram_id:
                return run
        return None

    async def _report_stop(
        self,
        run: AccountRun,
        kind: str,
        caught: BaseException | None = None,
    ) -> None:
        """Пишет человеку, почему клиент остановился, и убирает незавершённый вход.

        Args:
            run: Остановившийся прогон.
            kind: timeout, no2fa или other.
            caught: Исключение клиента, если kind=other.
        """
        if run.alive:
            if kind == "no2fa":
                await self._repository.mark_max_account_error(
                    run.account_id,
                    "нужна двухфакторная защита",
                )
                await self._events.two_factor_required(run.telegram_id)
                return
            await self._repository.mark_max_account_error(run.account_id, "соединение прервано")
            await self._events.session_lost(run.telegram_id)
            return
        if run.announce_link:
            await self._repository.delete_max_account(run.account_id)
            if kind == "timeout":
                await self._events.code_wait_expired(run.telegram_id)
            elif kind == "no2fa":
                await self._events.two_factor_required(run.telegram_id)
            else:
                self._note_login_error(run, caught)
                await self._events.link_failed(run.telegram_id)
            return
        await self._repository.mark_max_account_error(run.account_id, "не удалось войти")
        if kind == "no2fa":
            await self._events.two_factor_required(run.telegram_id)
            return
        await self._events.session_lost(run.telegram_id)


def _live_key(message: object) -> tuple[int, int] | None:
    """Пара чат и сообщение, чтобы сырой кадр не продублировал типизированное событие.

    Args:
        message: Сообщение MAX.

    Returns:
        Пара id или None.
    """
    chat_id = getattr(message, "chat_id", None)
    message_id = getattr(message, "id", None)
    try:
        if chat_id is None or message_id is None:
            return None
        return int(chat_id), int(message_id)
    except (TypeError, ValueError):
        return None


def _opcode(frame: object) -> int | None:
    """Код кадра или None.

    Args:
        frame: Кадр PyMax.

    Returns:
        Целое или None.
    """
    try:
        return int(getattr(frame, "opcode", -1))
    except (TypeError, ValueError):
        return None


class LoggingSmsAuthFlow(SmsAuthFlow):
    """SMS-вход, который пишет в лог ответ на запрос кода без токена."""

    def __init__(
        self,
        code_provider,
        password_provider=None,
        *,
        on_start_auth=None,
    ) -> None:
        """Сохраняет колбэк с полями AUTH_REQUEST.

        Args:
            code_provider: Поставщик SMS-кода.
            password_provider: Поставщик пароля 2FA.
            on_start_auth: sync (StartAuthResponse) -> None.
        """
        super().__init__(code_provider, password_provider)
        self._on_start_auth = on_start_auth

    async def authenticate(self, app):
        """Запрашивает код и логирует поля ответа AUTH_REQUEST.

        Args:
            app: Внутренний runtime PyMax.

        Returns:
            Результат SmsAuthFlow.
        """
        auth = app.api.auth
        original = auth.request_code

        async def request_code(phone: str):
            response = await original(phone)
            log.info("MaxManager", "ответ MAX на запрос кода", *auth_request_details(response))
            if self._on_start_auth is not None:
                self._on_start_auth(response)
            return response

        auth.request_code = request_code
        try:
            return await super().authenticate(app)
        finally:
            auth.request_code = original


class _HistoryNotice:
    """Передаёт в мост, кому писать про импорт истории."""

    def __init__(self, events: LoginEvents, telegram_id: int) -> None:
        """Сохраняет события и адресата.

        Args:
            events: Уведомления человеку.
            telegram_id: Куда писать.
        """
        self._events = events
        self._telegram_id = telegram_id

    async def started(self) -> None:
        """Импорт начался."""
        await self._events.history_import_started(self._telegram_id)

    async def finished(self) -> None:
        """Импорт закончился."""
        await self._events.history_import_finished(self._telegram_id)
