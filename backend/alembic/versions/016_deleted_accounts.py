"""Clerk ids whose accounts were erased.

Revision ID: 016_deleted_accounts
Revises: 015_waitlist_signups
Create Date: 2026-12-05

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "016_deleted_accounts"
down_revision: Union[str, None] = "015_waitlist_signups"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "deleted_accounts",
        sa.Column("clerk_id", sa.String(length=255), nullable=False),
        sa.Column("deleted_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("clerk_id"),
    )


def downgrade() -> None:
    op.drop_table("deleted_accounts")
