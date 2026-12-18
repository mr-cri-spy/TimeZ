"""Add verified email identity and one-time recovery tokens.

Revision ID: 0005_email_identity
Revises: 0004_security_center
"""
from alembic import op
from sqlalchemy import Column, DateTime, ForeignKey, String, text, text

revision = "0005_email_identity"
down_revision = "0004_security_center"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", Column("email_verified_at", DateTime(timezone=True), nullable=True))
    # Grandfather existing accounts; new production registrations must verify.
    op.execute(
        "UPDATE users SET email_verified_at = CURRENT_TIMESTAMP "
        "WHERE email_verified_at IS NULL"
    )
    op.create_table(
        "email_action_tokens",
        Column("id", String(36), primary_key=True),
        Column("user_id", String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        Column("purpose", String(32), nullable=False),
        Column("token_hash", String(64), nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
        Column("expires_at", DateTime(timezone=True), nullable=False),
        Column("used_at", DateTime(timezone=True), nullable=True),
        Column("revoked_at", DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_email_action_tokens_user_id", "email_action_tokens", ["user_id"])
    op.create_index(
        "ix_email_action_tokens_token_hash", "email_action_tokens", ["token_hash"], unique=True
    )
    op.create_index(
        "ix_email_action_tokens_user_purpose", "email_action_tokens", ["user_id", "purpose"]
    )
    op.create_index("ix_email_action_tokens_expiry", "email_action_tokens", ["expires_at"])
    op.create_index(
        "uq_email_action_tokens_active", "email_action_tokens", ["user_id", "purpose"],
        unique=True,
        sqlite_where=text("used_at IS NULL AND revoked_at IS NULL"),
        postgresql_where=text("used_at IS NULL AND revoked_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_email_action_tokens_active", table_name="email_action_tokens")
    op.drop_index("ix_email_action_tokens_expiry", table_name="email_action_tokens")
    op.drop_index("ix_email_action_tokens_user_purpose", table_name="email_action_tokens")
    op.drop_index("ix_email_action_tokens_token_hash", table_name="email_action_tokens")
    op.drop_index("ix_email_action_tokens_user_id", table_name="email_action_tokens")
    op.drop_table("email_action_tokens")
    op.drop_column("users", "email_verified_at")
