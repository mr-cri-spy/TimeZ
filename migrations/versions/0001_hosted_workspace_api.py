"""Create tenant-scoped hosted API tables.

Revision ID: 0001_hosted_api
Revises:
"""
from alembic import op

from timez.api.models import Base

revision = "0001_hosted_api"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    Base.metadata.create_all(bind=op.get_bind())


def downgrade() -> None:
    Base.metadata.drop_all(bind=op.get_bind())
