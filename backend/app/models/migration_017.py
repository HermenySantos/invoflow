"""Rows migration 017 hid, so its downgrade can show them again."""

from sqlalchemy import Column, String

from app.core.database import Base


class Migration017HiddenDocument(Base):
    __tablename__ = "migration_017_hidden_documents"

    document_id = Column(String(36), primary_key=True)
