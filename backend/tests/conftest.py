"""
Pytest configuration and fixtures for Invoflow backend tests.
"""

import os
import pytest
from typing import Generator
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import StaticPool

# Set test environment variables before importing app
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["AUTH_MOCK_MODE"] = "true"
os.environ["MOCK_AUTH"] = "1"
os.environ["STORAGE_MOCK_MODE"] = "true"
os.environ["OCR_MOCK_MODE"] = "true"
os.environ["APP_DEBUG"] = "true"

from app.main import app
from app.core.database import Base, get_db
from app.core.rate_limit import limiter


# Create test database engine (in-memory SQLite)
TEST_DATABASE_URL = "sqlite:///:memory:"
test_engine = create_engine(
    TEST_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)


def override_get_db() -> Generator[Session, None, None]:
    """Override database dependency for tests."""
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


# Override the database dependency
app.dependency_overrides[get_db] = override_get_db


@pytest.fixture(autouse=True)
def waitlist_confirmation_off(monkeypatch):
    """Signups do not call Resend unless a test sets a key on the settings object."""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "resend_api_key", "")


@pytest.fixture(autouse=True)
def reset_rate_limits():
    """Buckets live in process memory; one test's requests must not count against the next."""
    limiter.reset()
    yield


@pytest.fixture(scope="function")
def db() -> Generator[Session, None, None]:
    """Create a fresh database for each test."""
    Base.metadata.create_all(bind=test_engine)
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=test_engine)


@pytest.fixture(scope="function")
def client(db: Session) -> Generator[TestClient, None, None]:
    """Create a test client with fresh database."""
    Base.metadata.create_all(bind=test_engine)
    with TestClient(app) as c:
        yield c
    Base.metadata.drop_all(bind=test_engine)


@pytest.fixture
def mock_user_headers() -> dict:
    """Headers for mock authenticated user."""
    return {
        "X-Mock-User-Id": "test-user-001",
        "X-Mock-User-Email": "test@example.com",
    }
