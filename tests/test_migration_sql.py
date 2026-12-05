from pathlib import Path


def test_initial_migration_creates_service_tables_only() -> None:
    sql = Path("alembic/versions/20261203210000_initial_schema.py").read_text(encoding="utf-8")
    for name in ("telegram_user", "max_account", "max_chat", "message_link"):
        assert f'"bridge"."{name}"' in sql
    assert "session_ciphertext" in sql
    assert "notifications_muted" in sql
    assert "message_text" not in sql
    assert "message_link__telegram_uidx" in sql
    assert "message_link__max_message_idx" in sql
