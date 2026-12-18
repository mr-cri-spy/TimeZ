"""Add revocable auth sessions, login throttling, and workspace invites.

Revision ID: 0003_auth_governance
Revises: 0002_hosted_actuals
"""
from alembic import op
from sqlalchemy import Column, DateTime, ForeignKey, String, text

revision = "0003_auth_governance"
down_revision = "0002_hosted_actuals"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "auth_sessions",
        Column("id", String(36), primary_key=True),
        Column("user_id", String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
        Column("expires_at", DateTime(timezone=True), nullable=False),
        Column("revoked_at", DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"])
    op.create_index("ix_auth_sessions_expires_at", "auth_sessions", ["expires_at"])
    op.create_table(
        "refresh_tokens",
        Column("id", String(36), primary_key=True),
        Column("session_id", String(36), ForeignKey("auth_sessions.id", ondelete="CASCADE"),
               nullable=False),
        Column("token_hash", String(64), nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
        Column("expires_at", DateTime(timezone=True), nullable=False),
        Column("used_at", DateTime(timezone=True), nullable=True),
        Column("revoked_at", DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_refresh_tokens_session_id", "refresh_tokens", ["session_id"])
    op.create_index("ix_refresh_tokens_token_hash", "refresh_tokens", ["token_hash"], unique=True)
    op.create_table(
        "login_attempts",
        Column("id", String(36), primary_key=True),
        Column("subject_hash", String(64), nullable=False),
        Column("ip_hash", String(64), nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_login_attempts_subject_ip_created", "login_attempts",
        ["subject_hash", "ip_hash", "created_at"],
    )
    op.create_index(
        "ix_login_attempts_ip_created", "login_attempts", ["ip_hash", "created_at"]
    )
    op.create_table(
        "workspace_invites",
        Column("id", String(36), primary_key=True),
        Column("workspace_id", String(36), ForeignKey("workspaces.id", ondelete="CASCADE"),
               nullable=False),
        Column("email", String(320), nullable=False),
        Column("role", String(20), nullable=False),
        Column("token_hash", String(64), nullable=False),
        Column("invited_by", String(36), ForeignKey("users.id", ondelete="RESTRICT"),
               nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
        Column("expires_at", DateTime(timezone=True), nullable=False),
        Column("accepted_at", DateTime(timezone=True), nullable=True),
        Column("revoked_at", DateTime(timezone=True), nullable=True),
    )
    op.execute(text("""
        UPDATE workspace_invites SET revoked_at = CURRENT_TIMESTAMP
        WHERE accepted_at IS NULL AND revoked_at IS NULL AND expires_at <= CURRENT_TIMESTAMP
    """))
    op.execute(text("""
        UPDATE workspace_invites SET revoked_at = CURRENT_TIMESTAMP
        WHERE id IN (
            SELECT id FROM (
                SELECT id, ROW_NUMBER() OVER (
                    PARTITION BY workspace_id, email ORDER BY created_at DESC
                ) AS position
                FROM workspace_invites
                WHERE accepted_at IS NULL AND revoked_at IS NULL
            ) ranked WHERE position > 1
        )
    """))
    op.create_index("ix_workspace_invites_workspace_id", "workspace_invites", ["workspace_id"])
    op.create_index(
        "uq_workspace_invites_active_email", "workspace_invites",
        ["workspace_id", "email"], unique=True,
        sqlite_where=text("accepted_at IS NULL AND revoked_at IS NULL"),
        postgresql_where=text("accepted_at IS NULL AND revoked_at IS NULL"),
    )
    op.create_index("ix_workspace_invites_email", "workspace_invites", ["email"])
    op.create_index(
        "ix_workspace_invites_token_hash", "workspace_invites", ["token_hash"], unique=True
    )


def downgrade() -> None:
    op.drop_index("uq_workspace_invites_active_email", table_name="workspace_invites")
    op.drop_index("ix_workspace_invites_token_hash", table_name="workspace_invites")
    op.drop_index("ix_workspace_invites_email", table_name="workspace_invites")
    op.drop_index("ix_workspace_invites_workspace_id", table_name="workspace_invites")
    op.drop_table("workspace_invites")
    op.drop_index("ix_login_attempts_ip_created", table_name="login_attempts")
    op.drop_index("ix_login_attempts_subject_ip_created", table_name="login_attempts")
    op.drop_table("login_attempts")
    op.drop_index("ix_refresh_tokens_token_hash", table_name="refresh_tokens")
    op.drop_index("ix_refresh_tokens_session_id", table_name="refresh_tokens")
    op.drop_table("refresh_tokens")
    op.drop_index("ix_auth_sessions_expires_at", table_name="auth_sessions")
    op.drop_index("ix_auth_sessions_user_id", table_name="auth_sessions")
    op.drop_table("auth_sessions")
