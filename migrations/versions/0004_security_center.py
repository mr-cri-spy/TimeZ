"""Add user-visible security events and session inventory.

Revision ID: 0004_security_center
Revises: 0003_auth_governance
"""
from alembic import op
from sqlalchemy import Column, DateTime, ForeignKey, JSON, String, text

revision = "0004_security_center"
down_revision = "0003_auth_governance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "security_events",
        Column("id", String(36), primary_key=True),
        Column("user_id", String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
        Column(
            "session_id", String(36),
            ForeignKey("auth_sessions.id", ondelete="SET NULL"), nullable=True,
        ),
        Column("event_type", String(64), nullable=False),
        Column("subject_hash", String(64), nullable=True),
        Column("ip_hash", String(64), nullable=True),
        Column("details", JSON, nullable=False, server_default=text("'{}'")),
        Column("created_at", DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_security_events_user_id", "security_events", ["user_id"])
    op.create_index("ix_security_events_session_id", "security_events", ["session_id"])
    op.create_index("ix_security_events_created_at", "security_events", ["created_at"])
    op.create_index(
        "ix_security_events_user_created", "security_events", ["user_id", "created_at"]
    )
    op.create_index(
        "ix_security_events_type_created", "security_events", ["event_type", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_security_events_type_created", table_name="security_events")
    op.drop_index("ix_security_events_user_created", table_name="security_events")
    op.drop_index("ix_security_events_created_at", table_name="security_events")
    op.drop_index("ix_security_events_session_id", table_name="security_events")
    op.drop_index("ix_security_events_user_id", table_name="security_events")
    op.drop_table("security_events")
