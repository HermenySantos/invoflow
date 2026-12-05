"""One live document per user and storage key.

Duplicates keep the best row: an e-Fatura-linked row, then a reviewed or
confirmed row, then the most recently updated. The hidden ids are recorded
so downgrade can show those rows again. e-Fatura source keys may be shared.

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

_DUPLICATES = sa.text(
    """
    SELECT id FROM (
        SELECT id,
               ROW_NUMBER() OVER (
                   PARTITION BY user_id, storage_key
                   ORDER BY
                       CASE WHEN EXISTS (
                           SELECT 1 FROM efatura_links AS link
                           WHERE link.document_id = documents.id
                       ) THEN 0 ELSE 1 END,
                       CASE WHEN status IN ('ready', 'accountant_review') THEN 0 ELSE 1 END,
                       updated_at DESC,
                       id DESC
               ) AS rn
        FROM documents
        WHERE deleted_at IS NULL
          AND storage_key NOT LIKE 'efatura/%'
    ) ranked
    WHERE rn > 1
    """
)


def upgrade() -> None:
    op.create_table(
        "migration_017_hidden_documents",
        sa.Column("document_id", sa.String(length=36), primary_key=True),
    )
    bind = op.get_bind()
    duplicates = bind.execute(_DUPLICATES).fetchall()
    now = datetime.utcnow()
    for (doc_id,) in duplicates:
        bind.execute(
            sa.text(
                "INSERT INTO migration_017_hidden_documents (document_id) VALUES (:id)"
            ),
            {"id": doc_id},
        )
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
    # The unique index rejects the rows this revision hid, so it goes first.
    op.drop_index("uq_documents_user_storage_key", table_name="documents")
    op.execute(
        sa.text(
            """
            UPDATE documents
               SET deleted_at = NULL
             WHERE id IN (SELECT document_id FROM migration_017_hidden_documents)
            """
        )
    )
    op.drop_table("migration_017_hidden_documents")
