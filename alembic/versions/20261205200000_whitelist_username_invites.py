"""Username для поиска и отложенные приглашения по @username.

Revision ID: 20261205200000
Revises: 20261203210000
Create Date: 2026-12-05
"""

from alembic import op

revision = "20261205200000"
down_revision = "20261203210000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Добавляет username_lower и таблицу pending_invite."""
    op.execute(
        """
        ALTER TABLE "bridge"."telegram_user"
            ADD COLUMN "username_lower" CHARACTER VARYING
        """
    )
    op.execute(
        """
        UPDATE "bridge"."telegram_user"
        SET "username_lower" = LOWER("username")
        WHERE "username" IS NOT NULL
        """
    )
    op.execute(
        """
        CREATE INDEX "telegram_user__username_lower_idx"
            ON "bridge"."telegram_user" ("username_lower")
            WHERE "deleted" IS NULL AND "username_lower" IS NOT NULL
        """
    )
    op.execute(
        """
        CREATE TABLE "bridge"."pending_invite" (
            "id" SERIAL PRIMARY KEY,
            "username_lower" CHARACTER VARYING NOT NULL,
            "invited_by_telegram_id" BIGINT NOT NULL,
            "created" TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            CONSTRAINT "pending_invite__username_uidx" UNIQUE ("username_lower")
        )
        """
    )
    op.execute(
        """
        CREATE INDEX "pending_invite__username_lower_idx"
            ON "bridge"."pending_invite" ("username_lower")
        """
    )


def downgrade() -> None:
    """Убирает приглашения и колонку поиска."""
    op.execute('DROP TABLE IF EXISTS "bridge"."pending_invite"')
    op.execute('DROP INDEX IF EXISTS "bridge"."telegram_user__username_lower_idx"')
    op.execute(
        """
        ALTER TABLE "bridge"."telegram_user"
            DROP COLUMN IF EXISTS "username_lower"
        """
    )
