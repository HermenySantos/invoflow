"""Email waitlist. The client address is not a column."""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, String, UniqueConstraint

from app.core.database import Base


class WaitlistSignup(Base):
    """One normalised email that asked to hear when Invoflow opens."""

    __tablename__ = "waitlist_signups"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    email = Column(String(200), nullable=False)
    consent = Column(Boolean, nullable=False)
    utm_source = Column(String(200), nullable=True)
    utm_medium = Column(String(200), nullable=True)
    utm_campaign = Column(String(200), nullable=True)
    received_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (UniqueConstraint("email", name="uq_waitlist_signups_email"),)
