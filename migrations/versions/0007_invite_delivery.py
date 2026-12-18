"""Track workspace invitation email delivery state.

Revision ID: 0007_invite_delivery
Revises: 0006_totp_mfa
"""
from alembic import op
from sqlalchemy import Column, String

revision = "0007_invite_delivery"
down_revision = "0006_totp_mfa"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workspace_invites",
        Column("delivery_status", String(20), nullable=False, server_default="manual"),
    )


def downgrade() -> None:
    op.drop_column("workspace_invites", "delivery_status")
