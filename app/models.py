"""Таблицы сервиса: доступ, сессии, темы, пары id и индекс текста для поиска."""

import enum
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Общий базовый класс моделей."""


class UserRole(enum.StrEnum):
    """Роль в белом списке. Значения совпадают с PostgreSQL ENUM."""

    ADMIN = "ADMIN"
    USER = "USER"


class MaxAccountStatus(enum.StrEnum):
    """Состояние привязки аккаунта MAX."""

    PENDING = "PENDING"
    ACTIVE = "ACTIVE"
    ERROR = "ERROR"


class MessageDirection(enum.StrEnum):
    """Куда сообщение шло, когда мы запомнили пару id."""

    INCOMING = "INCOMING"
    OUTGOING = "OUTGOING"


def enum_values(enum_class: type[enum.Enum]) -> list[str]:
    """Возвращает значения enum для колонки, а не имена членов.

    Args:
        enum_class: Класс перечисления.

    Returns:
        Список строк в порядке объявления.
    """
    return [item.value for item in enum_class]


def _pg_enum(enum_class: type[enum.Enum], name: str) -> Enum:
    """Колонка ENUM. Тип создаёт миграция, не SQLAlchemy.

    Args:
        enum_class: Python-перечисление.
        name: Имя типа в PostgreSQL.

    Returns:
        Тип колонки.
    """
    return Enum(
        enum_class,
        name=name,
        native_enum=True,
        create_type=False,
        values_callable=enum_values,
    )


class TelegramUser(Base):
    """Человек из белого списка.

    Администратор — role ADMIN. Отключённые остаются в таблице: deleted заполнен.
    forum_chat_id — супергруппа с темами, куда складываются его чаты MAX.
    """

    __tablename__ = "telegram_user"
    __table_args__ = {"schema": "bridge"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    deleted: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, nullable=False)
    username: Mapped[str | None] = mapped_column(String, nullable=True)
    username_lower: Mapped[str | None] = mapped_column(String, nullable=True)
    display_name: Mapped[str | None] = mapped_column(String, nullable=True)
    first_name: Mapped[str | None] = mapped_column(String, nullable=True)
    last_name: Mapped[str | None] = mapped_column(String, nullable=True)
    role: Mapped[UserRole] = mapped_column(
        _pg_enum(UserRole, "user_role_enum"),
        nullable=False,
        default=UserRole.USER,
    )
    forum_chat_id: Mapped[int | None] = mapped_column(BigInteger, unique=True, nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PendingInvite(Base):
    """Ожидание первого /start от человека с нужным username."""

    __tablename__ = "pending_invite"
    __table_args__ = (
        UniqueConstraint("username_lower", name="pending_invite__username_uidx"),
        Index("pending_invite__username_lower_idx", "username_lower"),
        {"schema": "bridge"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username_lower: Mapped[str] = mapped_column(String, nullable=False)
    invited_by_telegram_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class MaxAccount(Base):
    """Один аккаунт MAX на одного человека из белого списка.

    session_ciphertext — сессия PyMax, зашифрованная ключом из окружения.
    Пока статус PENDING, человек ещё вводит код.
    """

    __tablename__ = "max_account"
    __table_args__ = (
        Index("max_account__user_id_idx", "user_id"),
        {"schema": "bridge"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("bridge.telegram_user.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    phone: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    max_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    display_name: Mapped[str | None] = mapped_column(String, nullable=True)
    session_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    status: Mapped[MaxAccountStatus] = mapped_column(
        _pg_enum(MaxAccountStatus, "max_account_status_enum"),
        nullable=False,
        default=MaxAccountStatus.PENDING,
    )
    last_error: Mapped[str | None] = mapped_column(String, nullable=True)
    created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class MaxChat(Base):
    """Чат MAX и тема форума, в которую он выведен.

    notifications_muted гасит звук Telegram, но сообщение всё равно пишется в тему.
    last_sync_message_id — курсор доставки. После него догон забирает всё новое.
    Пока курсора нет, в тему уходят только последние сообщения чата.
    """

    __tablename__ = "max_chat"
    __table_args__ = (
        UniqueConstraint(
            "max_account_id",
            "max_chat_id",
            name="max_chat__account_chat_uidx",
        ),
        Index("max_chat__max_account_id_idx", "max_account_id"),
        {"schema": "bridge"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    max_account_id: Mapped[int] = mapped_column(
        ForeignKey("bridge.max_account.id", ondelete="CASCADE"),
        nullable=False,
    )
    max_chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    title: Mapped[str | None] = mapped_column(String, nullable=True)
    chat_type: Mapped[str | None] = mapped_column(String, nullable=True)
    telegram_topic_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    notifications_muted: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false",
    )
    last_sync_message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class MessageLink(Base):
    """Пара id одного сообщения в MAX и в Telegram.

    Нужна для ответа и правки. Текст сообщения сюда не пишется.
    У альбома несколько строк с одним max_message_id.
    MAX → Telegram ищет индекс (max_chat_id, max_message_id).
    Telegram → MAX ищет уникальную пару (telegram_chat_id, telegram_message_id).
    """

    __tablename__ = "message_link"
    __table_args__ = (
        UniqueConstraint(
            "telegram_chat_id",
            "telegram_message_id",
            name="message_link__telegram_uidx",
        ),
        Index("message_link__max_chat_id_idx", "max_chat_id"),
        Index("message_link__max_message_idx", "max_chat_id", "max_message_id"),
        {"schema": "bridge"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    max_chat_id: Mapped[int] = mapped_column(
        ForeignKey("bridge.max_chat.id", ondelete="CASCADE"),
        nullable=False,
    )
    max_message_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    telegram_chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    telegram_message_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    direction: Mapped[MessageDirection] = mapped_column(
        _pg_enum(MessageDirection, "message_direction_enum"),
        nullable=False,
    )
    created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class StoredMessage(Base):
    """Текст сообщения MAX для поиска Mini App.

    Пишется только у своего аккаунта. search_text уже сложен: регистр и ё/е.
    Удаление в MAX убирает строку, чтобы поиск не вёл в пустоту.
    """

    __tablename__ = "stored_message"
    __table_args__ = (
        UniqueConstraint(
            "max_account_id",
            "max_chat_id",
            "max_message_id",
            name="stored_message__account_chat_message_uidx",
        ),
        Index(
            "stored_message__account_chat_time_idx",
            "max_account_id",
            "max_chat_id",
            "sent_ms",
            "max_message_id",
        ),
        Index(
            "stored_message__account_time_idx",
            "max_account_id",
            "sent_ms",
            "max_message_id",
        ),
        {"schema": "bridge"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    max_account_id: Mapped[int] = mapped_column(
        ForeignKey("bridge.max_account.id", ondelete="CASCADE"),
        nullable=False,
    )
    max_chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    max_message_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sent_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    search_text: Mapped[str] = mapped_column(Text, nullable=False)
    created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
