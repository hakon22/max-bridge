"""Схема моста: доступ, сессии MAX, чаты и соответствие id сообщений.

Revision ID: 20261203210000
Revises:
Create Date: 2026-12-03
"""

from alembic import op

revision = "20261203210000"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Создаёт схему bridge и служебные таблицы."""
    op.execute('CREATE SCHEMA IF NOT EXISTS "bridge"')
    op.execute(
        """
        CREATE TYPE "user_role_enum" AS ENUM ('ADMIN', 'USER')
        """
    )
    op.execute(
        """
        CREATE TYPE "max_account_status_enum" AS ENUM ('PENDING', 'ACTIVE', 'ERROR')
        """
    )
    op.execute(
        """
        CREATE TYPE "message_direction_enum" AS ENUM ('INCOMING', 'OUTGOING')
        """
    )
    op.execute(
        """
        CREATE TABLE "bridge"."telegram_user" (
            "id" SERIAL PRIMARY KEY,
            "created" TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            "updated" TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            "deleted" TIMESTAMP WITH TIME ZONE,
            "telegram_id" BIGINT NOT NULL,
            "username" CHARACTER VARYING,
            "display_name" CHARACTER VARYING,
            "first_name" CHARACTER VARYING,
            "last_name" CHARACTER VARYING,
            "role" "user_role_enum" NOT NULL DEFAULT 'USER',
            "forum_chat_id" BIGINT,
            "last_seen_at" TIMESTAMP WITH TIME ZONE,
            CONSTRAINT "telegram_user__telegram_id_uidx" UNIQUE ("telegram_id"),
            CONSTRAINT "telegram_user__forum_chat_id_uidx" UNIQUE ("forum_chat_id")
        )
        """
    )
    op.execute(
        """
        CREATE TABLE "bridge"."max_account" (
            "id" SERIAL PRIMARY KEY,
            "user_id" INTEGER NOT NULL,
            "phone" CHARACTER VARYING NOT NULL,
            "max_user_id" BIGINT,
            "display_name" CHARACTER VARYING,
            "session_ciphertext" BYTEA,
            "status" "max_account_status_enum" NOT NULL DEFAULT 'PENDING',
            "last_error" CHARACTER VARYING,
            "created" TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            "updated" TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            CONSTRAINT "max_account__user_id_fkey"
                FOREIGN KEY ("user_id") REFERENCES "bridge"."telegram_user" ("id") ON DELETE CASCADE,
            CONSTRAINT "max_account__phone_uidx" UNIQUE ("phone"),
            CONSTRAINT "max_account__user_id_uidx" UNIQUE ("user_id")
        )
        """
    )
    op.execute(
        """
        CREATE INDEX "max_account__user_id_idx"
            ON "bridge"."max_account" ("user_id")
        """
    )
    op.execute(
        """
        CREATE UNIQUE INDEX "max_account__max_user_id_idx"
            ON "bridge"."max_account" ("max_user_id")
            WHERE "max_user_id" IS NOT NULL
        """
    )
    op.execute(
        """
        CREATE TABLE "bridge"."max_chat" (
            "id" SERIAL PRIMARY KEY,
            "max_account_id" INTEGER NOT NULL,
            "max_chat_id" BIGINT NOT NULL,
            "title" CHARACTER VARYING,
            "chat_type" CHARACTER VARYING,
            "telegram_topic_id" BIGINT,
            "notifications_muted" BOOLEAN NOT NULL DEFAULT FALSE,
            "last_sync_message_id" BIGINT,
            "created" TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            "updated" TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            CONSTRAINT "max_chat__max_account_id_fkey"
                FOREIGN KEY ("max_account_id") REFERENCES "bridge"."max_account" ("id") ON DELETE CASCADE,
            CONSTRAINT "max_chat__account_chat_uidx" UNIQUE ("max_account_id", "max_chat_id")
        )
        """
    )
    op.execute(
        """
        CREATE INDEX "max_chat__max_account_id_idx"
            ON "bridge"."max_chat" ("max_account_id")
        """
    )
    op.execute(
        """
        CREATE TABLE "bridge"."message_link" (
            "id" SERIAL PRIMARY KEY,
            "max_chat_id" INTEGER NOT NULL,
            "max_message_id" BIGINT NOT NULL,
            "telegram_chat_id" BIGINT NOT NULL,
            "telegram_message_id" BIGINT NOT NULL,
            "direction" "message_direction_enum" NOT NULL,
            "created" TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            CONSTRAINT "message_link__max_chat_id_fkey"
                FOREIGN KEY ("max_chat_id") REFERENCES "bridge"."max_chat" ("id") ON DELETE CASCADE,
            CONSTRAINT "message_link__telegram_uidx" UNIQUE ("telegram_chat_id", "telegram_message_id")
        )
        """
    )
    op.execute(
        """
        CREATE INDEX "message_link__max_chat_id_idx"
            ON "bridge"."message_link" ("max_chat_id")
        """
    )
    op.execute(
        """
        CREATE INDEX "message_link__max_message_idx"
            ON "bridge"."message_link" ("max_chat_id", "max_message_id")
        """
    )


def downgrade() -> None:
    """Удаляет схему моста."""
    op.execute('DROP TABLE IF EXISTS "bridge"."message_link"')
    op.execute('DROP TABLE IF EXISTS "bridge"."max_chat"')
    op.execute('DROP TABLE IF EXISTS "bridge"."max_account"')
    op.execute('DROP TABLE IF EXISTS "bridge"."telegram_user"')
    op.execute('DROP TYPE IF EXISTS "message_direction_enum"')
    op.execute('DROP TYPE IF EXISTS "max_account_status_enum"')
    op.execute('DROP TYPE IF EXISTS "user_role_enum"')
    op.execute('DROP SCHEMA IF EXISTS "bridge" CASCADE')
