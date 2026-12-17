"""Add workspace-scoped execution actuals.

Revision ID: 0002_hosted_actuals
Revises: 0001_hosted_api
"""
from alembic import op
from sqlalchemy import (
    CheckConstraint, Column, DateTime, Float, ForeignKey, ForeignKeyConstraint, String,
)

revision = "0002_hosted_actuals"
down_revision = "0001_hosted_api"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workspace_actuals",
        Column("id", String(36), primary_key=True),
        Column("workspace_id", String(36), ForeignKey("workspaces.id", ondelete="CASCADE"),
               nullable=False),
        Column("project_id", String(36), nullable=False),
        Column("forecast_id", String(36), nullable=False),
        Column("task_name", String(120), nullable=False),
        Column("actual_hours", Float, nullable=False),
        Column("evidence_ref", String(1000), nullable=True),
        Column("notes", String(2000), nullable=True),
        Column("recorded_by", String(36), ForeignKey("users.id", ondelete="RESTRICT"),
               nullable=False),
        Column("recorded_at", DateTime(timezone=True), nullable=False),
        ForeignKeyConstraint(
            ["forecast_id", "project_id", "workspace_id"],
            ["workspace_forecasts.id", "workspace_forecasts.project_id",
             "workspace_forecasts.workspace_id"],
            ondelete="CASCADE", name="fk_actual_forecast_scope",
        ),
        CheckConstraint("actual_hours >= 0", name="ck_actual_nonnegative_hours"),
    )
    op.create_index("ix_workspace_actuals_workspace_id", "workspace_actuals", ["workspace_id"])
    op.create_index("ix_workspace_actuals_project_id", "workspace_actuals", ["project_id"])
    op.create_index("ix_workspace_actuals_forecast_id", "workspace_actuals", ["forecast_id"])


def downgrade() -> None:
    op.drop_index("ix_workspace_actuals_forecast_id", table_name="workspace_actuals")
    op.drop_index("ix_workspace_actuals_project_id", table_name="workspace_actuals")
    op.drop_index("ix_workspace_actuals_workspace_id", table_name="workspace_actuals")
    op.drop_table("workspace_actuals")
