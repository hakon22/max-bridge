"""Индекс текста сообщений для поиска Mini App.

Revision ID: 20270101120000
Revises: 20261205200000
Create Date: 2027-01-01
"""

from alembic import op

revision = "20270101120000"
down_revision = "20261205200000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Создаёт stored_message и индексы аккаунта."""
    op.execute(
        """
        CREATE TABLE "bridge"."stored_message" (
            "id" SERIAL PRIMARY KEY,
            "max_account_id" INTEGER NOT NULL
                REFERENCES "bridge"."max_account" ("id") ON DELETE CASCADE,
            "max_chat_id" BIGINT NOT NULL,
            "max_message_id" BIGINT NOT NULL,
            "sent_ms" BIGINT NOT NULL,
            "text" TEXT NOT NULL,
            "search_text" TEXT NOT NULL,
            "created" TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            CONSTRAINT "stored_message__account_chat_message_uidx"
                UNIQUE ("max_account_id", "max_chat_id", "max_message_id")
        )
        """
    )
    op.execute(
        """
        CREATE INDEX "stored_message__account_chat_time_idx"
            ON "bridge"."stored_message"
            ("max_account_id", "max_chat_id", "sent_ms", "max_message_id")
        """
    )
    op.execute(
        """
        CREATE INDEX "stored_message__account_time_idx"
            ON "bridge"."stored_message"
            ("max_account_id", "sent_ms", "max_message_id")
        """
    )


def downgrade() -> None:
    """Убирает индекс поиска."""
    op.execute('DROP TABLE IF EXISTS "bridge"."stored_message"')
