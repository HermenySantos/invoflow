from datetime import datetime

from sqlalchemy import Column, DateTime, String

from app.core.database import Base


class DeletedAccount(Base):
    """Clerk ids whose account was erased. A later token must not create a new user."""

    __tablename__ = "deleted_accounts"

    clerk_id = Column(String(255), primary_key=True)
    deleted_at = Column(DateTime, default=datetime.utcnow, nullable=False)
