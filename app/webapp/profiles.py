"""Имена и аватары.

В PyMax 2.5 смена контакта не является отдельным событием. ``EVENT_MAP``
знает про новое сообщение, правку, удаление, прочтение и ``NOTIF_CHAT``
(``on_chat_update``). ``NOTIF_CONTACT`` (131) и ``NOTIF_PROFILE`` (159)
до роутера доходят только сырым кадром ``on_raw``.

Поэтому Mini App слушает сырой кадр и обновление чата сразу, а ещё
перечитывает контакты через ``fetch_users``, когда открывают список или
раз в несколько минут. ``get_user`` для этого не годится: он отдаёт кэш
и не видит новое имя. ``fetch_users`` ходит в CONTACT_INFO.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass

from pymax.protocol import Opcode

from app.constants import PROFILE_REFRESH_TTL_SECONDS
from app.delivery.bridge import _chat_title, _chat_type, _own_id, _participant_ids
from app.logging import log
from app.webapp.present import chat_avatar_url

_TAG = "Profiles"
_CONTACT_OPCODES = {int(Opcode.NOTIF_CONTACT), int(Opcode.NOTIF_PROFILE)}


@dataclass(frozen=True)
class PeerFace:
    """Имя и картинка человека, как мы их запомнили."""

    user_id: int
    name: str | None
    avatar_url: str | None
    photo_id: int | None


@dataclass(frozen=True)
class ChatFace:
    """Подпись чата, которую видят и тема форума, и Mini App."""

    chat_id: int
    title: str
    avatar_url: str | None
    chat_type: str | None


@dataclass(frozen=True)
class ProfileChange:
    """Чат, у которого сменилось имя или аватар."""

    face: ChatFace
    title_changed: bool
    avatar_changed: bool
    previous_title: str | None


class _LooseName:
    """Имя, которого хватает ``_person_name``, если кадр не собрался в User."""

    def __init__(self, name: str | None, first_name: str | None, last_name: str | None) -> None:
        """Сохраняет куски имени.

        Args:
            name: Полное имя.
            first_name: Имя.
            last_name: Фамилия.
        """
        self.name = name
        self.first_name = first_name
        self.last_name = last_name


class LooseContact:
    """Контакт из сырого кадра, когда модель PyMax его не приняла."""

    def __init__(self, peer: PeerFace, first_name: str | None, last_name: str | None) -> None:
        """Собирает объект с теми полями, которые читает заголовок чата.

        Args:
            peer: Уже разобранное лицо.
            first_name: Имя, если полного нет.
            last_name: Фамилия.
        """
        self.id = peer.user_id
        self.names = [_LooseName(peer.name, first_name, last_name)] if peer.name else []
        self.options: list[str] = []
        self.base_url = peer.avatar_url
        self.base_raw_url = peer.avatar_url
        self.photo_id = peer.photo_id


class ProfileBook:
    """Память процесса: с чем сравнивать следующий ответ MAX."""

    def __init__(self, clock: Callable[[], float] | None = None) -> None:
        """Пустая память.

        Args:
            clock: Время. В тестах подменяется, чтобы не ждать TTL.
        """
        self._clock = clock or time.monotonic
        self._faces: dict[int, dict[int, ChatFace]] = {}
        self._refreshed_at: dict[int, float] = {}

    def fresh(self, account_id: int, ttl: float = PROFILE_REFRESH_TTL_SECONDS) -> bool:
        """Не пора ли снова спрашивать MAX.

        Args:
            account_id: max_account.id.
            ttl: Сколько секунд верить прошлому опросу.

        Returns:
            True, если полный опрос уже был и ещё свежий.
        """
        last = self._refreshed_at.get(account_id)
        if last is None:
            return False
        return self._clock() - last < ttl

    def take_changes(
        self,
        account_id: int,
        faces: dict[int, ChatFace],
        stored_titles: dict[int, str],
    ) -> list[ProfileChange]:
        """Сравнивает полный список с памятью и запоминает его как свежий.

        Первый снимок молчит, если имя уже такое же, как в базе.
        После рестарта база и есть прошлая подпись темы.

        Args:
            account_id: max_account.id.
            faces: Текущие лица чатов.
            stored_titles: Имена из max_chat.

        Returns:
            Только реальные изменения.
        """
        previous = self._faces.get(account_id, {})
        changes = [
            change
            for chat_id, face in faces.items()
            if (change := _diff(previous.get(chat_id), face, stored_titles.get(chat_id)))
        ]
        self._faces[account_id] = dict(faces)
        self._refreshed_at[account_id] = self._clock()
        return changes

    def note(
        self,
        account_id: int,
        faces: dict[int, ChatFace],
        stored_titles: dict[int, str],
    ) -> list[ProfileChange]:
        """Обновляет несколько чатов и не сдвигает TTL полного опроса.

        Args:
            account_id: max_account.id.
            faces: Чаты, которых коснулось событие.
            stored_titles: Имена из базы.

        Returns:
            Изменения среди этих чатов.
        """
        current = dict(self._faces.get(account_id, {}))
        changes: list[ProfileChange] = []
        for chat_id, face in faces.items():
            change = _diff(current.get(chat_id), face, stored_titles.get(chat_id))
            if change is not None:
                changes.append(change)
            current[chat_id] = face
        self._faces[account_id] = current
        return changes

    def restore_title(self, account_id: int, chat_id: int, title: str) -> None:
        """Возвращает старое имя, если тему переименовать не удалось.

        Args:
            account_id: max_account.id.
            chat_id: Чат MAX.
            title: Имя, которое ещё висит на теме.
        """
        current = self._faces.get(account_id)
        if not current or chat_id not in current:
            return
        face = current[chat_id]
        current[chat_id] = ChatFace(face.chat_id, title, face.avatar_url, face.chat_type)

    def forget(self, account_id: int, chat_id: int) -> None:
        """Забывает чат, чтобы следующий опрос сравнил его с базой заново.

        Args:
            account_id: max_account.id.
            chat_id: Чат MAX.
        """
        current = self._faces.get(account_id)
        if current is not None:
            current.pop(chat_id, None)


def _diff(old: ChatFace | None, face: ChatFace, stored: str | None) -> ProfileChange | None:
    """Одно сравнение.

    Args:
        old: Что уже помним, или None.
        face: Что пришло сейчас.
        stored: Имя в базе, если памяти ещё нет.

    Returns:
        Изменение или None.
    """
    if old is None:
        if stored is not None and stored != face.title:
            return ProfileChange(face, True, False, stored)
        return None
    title_changed = old.title != face.title
    avatar_changed = old.avatar_url != face.avatar_url
    if not title_changed and not avatar_changed:
        return None
    return ProfileChange(face, title_changed, avatar_changed, old.title)


def is_profile_notice(frame: object) -> bool:
    """Кадр про человека, а не про сообщение.

    Args:
        frame: Сырой кадр PyMax.

    Returns:
        True для NOTIF_CONTACT и NOTIF_PROFILE.
    """
    try:
        opcode = int(getattr(frame, "opcode", -1))
    except (TypeError, ValueError):
        return False
    return opcode in _CONTACT_OPCODES


def users_from_payload(payload: object) -> list:
    """Достаёт контакты из кадра уведомления.

    Args:
        payload: payload кадра. Бывает contact, contacts или profile.

    Returns:
        User PyMax или LooseContact. Пустой список, если разбирать нечего.
    """
    found: list = []
    for item in _contact_dicts(payload):
        user = _user_from_mapping(item)
        if user is not None:
            found.append(user)
    return found


def face_from_chat(client: object, chat: object) -> ChatFace | None:
    """Лицо одного чата по текущим контактам клиента.

    Args:
        client: Клиент MAX.
        chat: Чат.

    Returns:
        Лицо или None, если у чата нет id.
    """
    raw_id = getattr(chat, "id", None)
    try:
        chat_id = int(raw_id)
    except (TypeError, ValueError):
        return None
    return ChatFace(
        chat_id=chat_id,
        title=_chat_title(client, chat),
        avatar_url=chat_avatar_url(client, chat),
        chat_type=_chat_type(chat),
    )


def faces_from_client(client: object) -> dict[int, ChatFace]:
    """Лица всех чатов, которые сейчас лежат на клиенте.

    Args:
        client: Клиент MAX.

    Returns:
        Словарь по id чата.
    """
    faces: dict[int, ChatFace] = {}
    for chat in getattr(client, "chats", None) or []:
        face = face_from_chat(client, chat)
        if face is not None:
            faces[face.chat_id] = face
    return faces


def merge_contacts(client: object, users: list) -> None:
    """Подменяет контакты свежими объектами, не выкидывая остальных.

    Args:
        client: Клиент со списком contacts.
        users: Новые контакты.
    """
    contacts = getattr(client, "contacts", None)
    if contacts is None or not users:
        return
    fresh = {int(user.id): user for user in users if getattr(user, "id", None) is not None}
    seen: set[int] = set()
    for index, user in enumerate(list(contacts)):
        user_id = getattr(user, "id", None)
        if user_id is None:
            continue
        try:
            user_id = int(user_id)
        except (TypeError, ValueError):
            continue
        seen.add(user_id)
        if user_id in fresh:
            contacts[index] = fresh.pop(user_id)
    for user in fresh.values():
        if int(user.id) not in seen:
            contacts.append(user)


def replace_chat(client: object, chat: object) -> None:
    """Кладёт обновлённый чат в список клиента.

    Args:
        client: Клиент.
        chat: Чат из NOTIF_CHAT.
    """
    chats = getattr(client, "chats", None)
    if chats is None or getattr(chat, "id", None) is None:
        return
    for index, item in enumerate(chats):
        if getattr(item, "id", None) == chat.id:
            chats[index] = chat
            return
    chats.append(chat)


def affected_chats(client: object, user_ids: set[int]) -> list:
    """Диалоги, в которых сидит один из этих людей.

    Args:
        client: Клиент.
        user_ids: Кого переименовали.

    Returns:
        Чаты, чью подпись надо пересчитать.
    """
    if not user_ids:
        return []
    found = []
    for chat in getattr(client, "chats", None) or []:
        if _chat_type(chat) != "DIALOG":
            continue
        peers = _participant_ids(chat)
        me = _own_id(client)
        if me is not None:
            peers.discard(me)
        if peers & user_ids:
            found.append(chat)
    return found


async def reload_peers(client: object) -> None:
    """Перечитывает собеседников диалогов, минуя кэш get_user.

    Args:
        client: Клиент с fetch_users.
    """
    fetch = getattr(client, "fetch_users", None)
    if fetch is None:
        return
    me = _own_id(client)
    wanted: list[int] = []
    seen: set[int] = set()
    for chat in getattr(client, "chats", None) or []:
        if _chat_type(chat) != "DIALOG":
            continue
        for peer in _participant_ids(chat):
            if peer == me or peer in seen or peer == 0:
                continue
            seen.add(peer)
            wanted.append(peer)
    if not wanted:
        return
    try:
        users = await fetch(wanted)
    except Exception as error:
        log.warning(_TAG, "контакты не перечитались", error)
        return
    merge_contacts(client, list(users or []))


class ProfileRefresher:
    """Сравнивает лица, переименовывает тему и пишет в сокет."""

    def __init__(
        self,
        bridge: object,
        hub: object,
        *,
        clock: Callable[[], float] | None = None,
        ttl: float = PROFILE_REFRESH_TTL_SECONDS,
    ) -> None:
        """Сохраняет, куда сообщать об изменении.

        Args:
            bridge: Умеет refresh_topic_title.
            hub: Рассылка Mini App.
            clock: Время для TTL.
            ttl: Пауза между полными опросами.
        """
        self._bridge = bridge
        self._hub = hub
        self._book = ProfileBook(clock)
        self._ttl = ttl

    def fresh(self, account_id: int) -> bool:
        """Пора ли пропускать полный опрос.

        Args:
            account_id: max_account.id.

        Returns:
            True, если снимок ещё свежий.
        """
        return self._book.fresh(account_id, self._ttl)

    async def sync(
        self,
        run: object,
        repository: object,
        *,
        force: bool = False,
    ) -> list[ProfileChange]:
        """Полный проход по чатам клиента.

        Список чатов к этому моменту уже должен лежать на клиенте.
        Пустой список TTL не закрывает: следующий заход попробует снова.

        Args:
            run: Прогон с client, account_id и telegram_id.
            repository: Откуда взять сохранённые имена тем.
            force: Не смотреть на TTL.

        Returns:
            Что изменилось.
        """
        if not force and self.fresh(run.account_id):
            return []
        chats = list(getattr(run.client, "chats", None) or [])
        if not chats:
            return []
        await reload_peers(run.client)
        faces = faces_from_client(run.client)
        if not faces:
            return []
        stored = await _stored_titles(repository, run.account_id)
        changes = self._book.take_changes(run.account_id, faces, stored)
        await self._apply(run, changes)
        return changes

    async def note_chats(self, run: object, repository: object, chats: list) -> list[ProfileChange]:
        """Событие коснулось нескольких чатов.

        Args:
            run: Прогон.
            repository: Сохранённые имена.
            chats: Чаты, которые надо пересчитать.

        Returns:
            Изменения.
        """
        faces: dict[int, ChatFace] = {}
        for chat in chats:
            face = face_from_chat(run.client, chat)
            if face is not None:
                faces[face.chat_id] = face
        if not faces:
            return []
        stored = await _stored_titles(repository, run.account_id)
        changes = self._book.note(run.account_id, faces, stored)
        await self._apply(run, changes)
        return changes

    async def ingest_frame(
        self,
        run: object,
        frame: object,
        repository: object,
    ) -> list[ProfileChange]:
        """Сырой кадр контакта или профиля.

        Args:
            run: Прогон.
            frame: Кадр PyMax.
            repository: Сохранённые имена.

        Returns:
            Изменения диалогов этих людей. Чужой opcode ничего не делает.
        """
        if not is_profile_notice(frame):
            return []
        users = users_from_payload(getattr(frame, "payload", None))
        if not users:
            return []
        merge_contacts(run.client, users)
        user_ids = {int(user.id) for user in users}
        return await self.note_chats(run, repository, affected_chats(run.client, user_ids))

    async def _apply(self, run: object, changes: list[ProfileChange]) -> None:
        """Переименовывает тему и шлёт событие в Mini App.

        Args:
            run: Чей аккаунт.
            changes: Что изменилось.
        """
        for change in changes:
            if change.title_changed:
                try:
                    await self._bridge.refresh_topic_title(
                        run.account_id,
                        change.face.chat_id,
                        change.face.title,
                        change.face.chat_type,
                    )
                except Exception as error:
                    log.error(_TAG, "тему не переименовал", f"chat={change.face.chat_id}", error)
                    if change.previous_title is not None:
                        self._book.restore_title(
                            run.account_id,
                            change.face.chat_id,
                            change.previous_title,
                        )
                    else:
                        self._book.forget(run.account_id, change.face.chat_id)
                    continue
            try:
                await self._hub.publish(run.telegram_id, _event(change))
            except Exception as error:
                log.error(_TAG, "сокет не узнал о профиле", error)


def _event(change: ProfileChange) -> dict:
    """Событие сокета о новом имени или аватаре.

    Args:
        change: Изменение.

    Returns:
        JSON.
    """
    from app.webapp.present import _version, json_id

    return {
        "type": "profile",
        "chatId": json_id(change.face.chat_id) or "0",
        "title": change.face.title,
        "hasAvatar": change.face.avatar_url is not None,
        "avatarVersion": _version(change.face.avatar_url),
    }


async def _stored_titles(repository: object, account_id: int) -> dict[int, str]:
    """Имена чатов, которые уже лежат в базе.

    Args:
        repository: Репозиторий.
        account_id: max_account.id.

    Returns:
        max_chat_id → title. Пусто, если метода нет.
    """
    getter = getattr(repository, "list_account_chats", None)
    if getter is None:
        return {}
    rows = await getter(account_id)
    stored: dict[int, str] = {}
    for row in rows or []:
        try:
            chat_id = int(row.max_chat_id)
        except (TypeError, ValueError, AttributeError):
            continue
        title = getattr(row, "title", None) or ""
        stored[chat_id] = title
    return stored


def _contact_dicts(payload: object) -> list[dict]:
    """Словари контактов из разных форм кадра.

    Args:
        payload: payload или None.

    Returns:
        Список словарей.
    """
    if not isinstance(payload, dict):
        return []
    items: list[dict] = []
    contact = payload.get("contact")
    if isinstance(contact, dict):
        items.append(contact)
    contacts = payload.get("contacts")
    if isinstance(contacts, list):
        items.extend(item for item in contacts if isinstance(item, dict))
    profile = payload.get("profile")
    if isinstance(profile, dict):
        nested = profile.get("contact")
        items.append(nested if isinstance(nested, dict) else profile)
    return items


def _user_from_mapping(item: dict):
    """Пробует модель PyMax, иначе собирает свободный контакт.

    Args:
        item: Словарь контакта.

    Returns:
        Контакт или None, если нет id.
    """
    try:
        from pymax.types.domain import User

        return User.model_validate(item)
    except Exception:
        peer = _peer_from_mapping(item)
        if peer is None:
            return None
        return LooseContact(peer, _str(item.get("firstName") or item.get("first_name")), None)


def _peer_from_mapping(item: dict) -> PeerFace | None:
    """Имя и ссылка без модели PyMax.

    Args:
        item: Словарь.

    Returns:
        Лицо или None.
    """
    raw_id = item.get("id")
    try:
        user_id = int(raw_id)
    except (TypeError, ValueError):
        return None
    name = None
    names = item.get("names")
    if isinstance(names, list):
        for entry in names:
            if not isinstance(entry, dict):
                continue
            full = entry.get("name")
            if isinstance(full, str) and full.strip():
                name = full.strip()
                break
            parts = [
                part
                for part in (
                    entry.get("firstName") or entry.get("first_name"),
                    entry.get("lastName") or entry.get("last_name"),
                )
                if isinstance(part, str) and part.strip()
            ]
            if parts:
                name = " ".join(parts)
                break
    avatar = item.get("baseUrl") or item.get("base_url") or item.get("baseRawUrl")
    photo = item.get("photoId", item.get("photo_id"))
    try:
        photo_id = int(photo) if photo is not None else None
    except (TypeError, ValueError):
        photo_id = None
    return PeerFace(
        user_id=user_id,
        name=name,
        avatar_url=avatar if isinstance(avatar, str) and avatar.startswith("http") else None,
        photo_id=photo_id,
    )


def _str(value: object) -> str | None:
    """Строка или None.

    Args:
        value: Поле кадра.

    Returns:
        Непустая строка или None.
    """
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None
