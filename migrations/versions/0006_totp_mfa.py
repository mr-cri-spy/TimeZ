"""Add TOTP MFA challenges and one-time recovery codes.

Revision ID: 0006_totp_mfa
Revises: 0005_email_identity
"""
from alembic import op
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String

revision = "0006_totp_mfa"
down_revision = "0005_email_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", Column("totp_secret_encrypted", String(512), nullable=True))
    op.add_column("users", Column("mfa_enabled_at", DateTime(timezone=True), nullable=True))
    op.create_table(
        "mfa_challenges",
        Column("id", String(36), primary_key=True),
        Column("user_id", String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        Column("token_hash", String(64), nullable=False, unique=True),
        Column("created_at", DateTime(timezone=True), nullable=False),
        Column("expires_at", DateTime(timezone=True), nullable=False),
        Column("used_at", DateTime(timezone=True), nullable=True),
        Column("attempts", Integer, nullable=False, server_default="0"),
    )
    op.create_index("ix_mfa_challenges_user_id", "mfa_challenges", ["user_id"])
    op.create_index(
        "ix_mfa_challenges_token_hash", "mfa_challenges", ["token_hash"], unique=True
    )
    op.create_index(
        "ix_mfa_challenges_user_expiry", "mfa_challenges", ["user_id", "expires_at"]
    )
    op.create_table(
        "mfa_recovery_codes",
        Column("id", String(36), primary_key=True),
        Column("user_id", String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        Column("code_hash", String(64), nullable=False, unique=True),
        Column("created_at", DateTime(timezone=True), nullable=False),
        Column("used_at", DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_mfa_recovery_codes_user_id", "mfa_recovery_codes", ["user_id"])
    op.create_index(
        "ix_mfa_recovery_codes_code_hash", "mfa_recovery_codes", ["code_hash"], unique=True
    )
    op.create_index(
        "ix_mfa_recovery_codes_user_used", "mfa_recovery_codes", ["user_id", "used_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_mfa_recovery_codes_user_used", table_name="mfa_recovery_codes")
    op.drop_index("ix_mfa_recovery_codes_code_hash", table_name="mfa_recovery_codes")
    op.drop_index("ix_mfa_recovery_codes_user_id", table_name="mfa_recovery_codes")
    op.drop_table("mfa_recovery_codes")
    op.drop_index("ix_mfa_challenges_user_expiry", table_name="mfa_challenges")
    op.drop_index("ix_mfa_challenges_token_hash", table_name="mfa_challenges")
    op.drop_index("ix_mfa_challenges_user_id", table_name="mfa_challenges")
    op.drop_table("mfa_challenges")
    op.drop_column("users", "mfa_enabled_at")
    op.drop_column("users", "totp_secret_encrypted")
