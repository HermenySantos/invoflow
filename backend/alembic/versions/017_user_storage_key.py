"""One live document per user and storage key.

Revision ID: 017_user_storage_key
Revises: 016_deleted_accounts
Create Date: 2026-12-05

"""

from datetime import datetime
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "017_user_storage_key"
down_revision: Union[str, None] = "016_deleted_accounts"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    duplicates = bind.execute(
        sa.text(
            """
            SELECT id FROM (
                SELECT id,
                       ROW_NUMBER() OVER (
                           PARTITION BY user_id, storage_key
                           ORDER BY created_at ASC, id ASC
                       ) AS rn
                FROM documents
                WHERE deleted_at IS NULL
                  AND storage_key NOT LIKE 'efatura/%'
            ) ranked
            WHERE rn > 1
            """
        )
    ).fetchall()
    now = datetime.utcnow()
    for (doc_id,) in duplicates:
        bind.execute(
            sa.text("UPDATE documents SET deleted_at = :now WHERE id = :id"),
            {"now": now, "id": doc_id},
        )
    op.create_index(
        "uq_documents_user_storage_key",
        "documents",
        ["user_id", "storage_key"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL AND storage_key NOT LIKE 'efatura/%'"),
        sqlite_where=sa.text("deleted_at IS NULL AND storage_key NOT LIKE 'efatura/%'"),
    )


def downgrade() -> None:
    op.drop_index("uq_documents_user_storage_key", table_name="documents")
