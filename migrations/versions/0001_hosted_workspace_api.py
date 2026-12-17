"""Create the v0.7 hosted workspace API schema.

Revision ID: 0001_hosted_api
Revises:
"""
from alembic import op
from sqlalchemy import (
    Column, DateTime, ForeignKey, ForeignKeyConstraint, JSON, String,
    UniqueConstraint,
)

revision = "0001_hosted_api"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        Column("id", String(36), primary_key=True),
        Column("email", String(320), nullable=False),
        Column("password_hash", String(512), nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.create_table(
        "workspaces",
        Column("id", String(36), primary_key=True),
        Column("name", String(120), nullable=False),
        Column("owner_user_id", String(36), ForeignKey("users.id", ondelete="RESTRICT"),
               nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "workspace_memberships",
        Column("workspace_id", String(36), ForeignKey("workspaces.id", ondelete="CASCADE"),
               primary_key=True),
        Column("user_id", String(36), ForeignKey("users.id", ondelete="CASCADE"),
               primary_key=True),
        Column("role", String(20), nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "workspace_projects",
        Column("id", String(36), primary_key=True),
        Column("workspace_id", String(36), ForeignKey("workspaces.id", ondelete="CASCADE"),
               nullable=False),
        Column("name", String(120), nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
        UniqueConstraint("workspace_id", "name", name="uq_project_workspace_name"),
        UniqueConstraint("id", "workspace_id", name="uq_project_id_workspace"),
    )
    op.create_index("ix_workspace_projects_workspace_id", "workspace_projects", ["workspace_id"])
    op.create_table(
        "workspace_forecasts",
        Column("id", String(36), primary_key=True),
        Column("workspace_id", String(36), ForeignKey("workspaces.id", ondelete="CASCADE"),
               nullable=False),
        Column("project_id", String(36), nullable=False),
        Column("tasks", JSON, nullable=False),
        Column("estimate", JSON, nullable=False),
        Column("created_by", String(36), ForeignKey("users.id", ondelete="RESTRICT"),
               nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
        ForeignKeyConstraint(
            ["project_id", "workspace_id"],
            ["workspace_projects.id", "workspace_projects.workspace_id"],
            ondelete="CASCADE", name="fk_forecast_project_workspace",
        ),
        UniqueConstraint("id", "project_id", "workspace_id", name="uq_forecast_scope"),
    )
    op.create_index("ix_workspace_forecasts_workspace_id", "workspace_forecasts", ["workspace_id"])
    op.create_index("ix_workspace_forecasts_project_id", "workspace_forecasts", ["project_id"])
    op.create_table(
        "workspace_audit_events",
        Column("id", String(36), primary_key=True),
        Column("workspace_id", String(36), ForeignKey("workspaces.id", ondelete="CASCADE"),
               nullable=False),
        Column("actor_user_id", String(36), ForeignKey("users.id", ondelete="RESTRICT"),
               nullable=False),
        Column("action", String(80), nullable=False),
        Column("resource_type", String(40), nullable=False),
        Column("resource_id", String(36), nullable=False),
        Column("details", JSON, nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_workspace_audit_events_workspace_id", "workspace_audit_events", ["workspace_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_workspace_audit_events_workspace_id", table_name="workspace_audit_events")
    op.drop_table("workspace_audit_events")
    op.drop_index("ix_workspace_forecasts_project_id", table_name="workspace_forecasts")
    op.drop_index("ix_workspace_forecasts_workspace_id", table_name="workspace_forecasts")
    op.drop_table("workspace_forecasts")
    op.drop_index("ix_workspace_projects_workspace_id", table_name="workspace_projects")
    op.drop_table("workspace_projects")
    op.drop_table("workspace_memberships")
    op.drop_table("workspaces")
    op.drop_index("ix_users_email", table_name="users")
    op.drop_table("users")
