from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect


def test_full_alembic_chain_creates_security_center(tmp_path, monkeypatch):
    monkeypatch.delenv("TIMEZ_API_DATABASE_URL", raising=False)
    monkeypatch.delenv("TIMEZ_ENV", raising=False)
    database = tmp_path / "migrations.db"
    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database}")

    command.upgrade(config, "head")

    engine = create_engine(f"sqlite:///{database}")
    try:
        inspector = inspect(engine)
        assert "security_events" in inspector.get_table_names()
        assert "email_action_tokens" in inspector.get_table_names()
        assert "mfa_challenges" in inspector.get_table_names()
        assert "mfa_recovery_codes" in inspector.get_table_names()
        challenge_indexes = {
            item["name"] for item in inspector.get_indexes("mfa_challenges")
        }
        recovery_indexes = {
            item["name"] for item in inspector.get_indexes("mfa_recovery_codes")
        }
        assert "ix_mfa_challenges_user_expiry" in challenge_indexes
        assert "ix_mfa_recovery_codes_user_used" in recovery_indexes
        user_columns = {item["name"] for item in inspector.get_columns("users")}
        assert "email_verified_at" in user_columns
        assert "totp_secret_encrypted" in user_columns
        assert "mfa_enabled_at" in user_columns
        email_indexes = {
            item["name"] for item in inspector.get_indexes("email_action_tokens")
        }
        assert "ix_email_action_tokens_user_purpose" in email_indexes
        assert "ix_email_action_tokens_expiry" in email_indexes
        assert "ix_email_action_tokens_token_hash" in email_indexes
        indexes = {item["name"] for item in inspector.get_indexes("security_events")}
        assert "ix_security_events_user_created" in indexes
        assert "ix_security_events_type_created" in indexes
        assert "ix_security_events_created_at" in indexes
        with engine.connect() as connection:
            revision = connection.exec_driver_sql(
                "SELECT version_num FROM alembic_version"
            ).scalar_one()
        assert revision == "0006_totp_mfa"
    finally:
        engine.dispose()


def test_existing_users_are_grandfathered_as_verified(tmp_path, monkeypatch):
    monkeypatch.delenv("TIMEZ_API_DATABASE_URL", raising=False)
    monkeypatch.delenv("TIMEZ_ENV", raising=False)
    database = tmp_path / "existing-users.db"
    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database}")
    command.upgrade(config, "0004_security_center")
    engine = create_engine(f"sqlite:///{database}")
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO users (id, email, password_hash, created_at) "
                "VALUES ('legacy-user', 'legacy@example.com', 'hash', CURRENT_TIMESTAMP)"
            )
        command.upgrade(config, "head")
        with engine.connect() as connection:
            verified_at = connection.exec_driver_sql(
                "SELECT email_verified_at FROM users WHERE id = 'legacy-user'"
            ).scalar_one()
        assert verified_at is not None
    finally:
        engine.dispose()
