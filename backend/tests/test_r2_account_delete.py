"""Account erase against R2, simulated with moto. Mock storage never reaches this path."""

import uuid

import boto3
import pytest
from fastapi.testclient import TestClient
from moto import mock_aws
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import CurrentUser, get_current_user
from app.main import app
from app.models.document import Document
from app.models.user import User
from app.services.storage import get_storage_service


@pytest.fixture
def r2(monkeypatch):
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket="invoflow-test")
        storage = get_storage_service()
        monkeypatch.setattr(storage, "mock_mode", False)
        monkeypatch.setattr(storage, "s3_client", client)
        monkeypatch.setattr(storage, "bucket_name", "invoflow-test")
        yield storage, client


def test_list_and_delete_prefix_use_the_bucket(r2):
    storage, client = r2
    client.put_object(Bucket="invoflow-test", Key="user_r2/a.txt", Body=b"a")
    client.put_object(Bucket="invoflow-test", Key="user_r2/nested/b.txt", Body=b"b")
    client.put_object(Bucket="invoflow-test", Key="other/c.txt", Body=b"c")

    assert set(storage.list_prefix("user_r2/")) == {"user_r2/a.txt", "user_r2/nested/b.txt"}
    assert storage.delete_prefix("user_r2/") == []
    assert storage.list_prefix("user_r2/") == []
    assert client.get_object(Bucket="invoflow-test", Key="other/c.txt")["Body"].read() == b"c"


def _seed(db: Session, client_s3, clerk_id: str) -> None:
    user = User(clerk_id=clerk_id, email="r2@example.com")
    db.add(user)
    db.commit()
    db.refresh(user)
    db.add(
        Document(
            user_id=user.id,
            storage_key=f"{clerk_id}/doc.bin",
            original_filename="doc.bin",
            mime_type="application/octet-stream",
            status="ready",
        )
    )
    db.commit()
    client_s3.put_object(Bucket="invoflow-test", Key=f"{clerk_id}/doc.bin", Body=b"doc")
    client_s3.put_object(Bucket="invoflow-test", Key=f"{clerk_id}/stray.bin", Body=b"stray")


def test_r2_delete_removes_objects_and_calls_clerk(client: TestClient, db: Session, r2, monkeypatch):
    storage, s3 = r2
    clerk_id = f"user_{uuid.uuid4().hex[:8]}"
    _seed(db, s3, clerk_id)
    called = []
    monkeypatch.setattr(get_settings(), "clerk_secret_key", "sk_test_fixture")
    monkeypatch.setattr("app.services.account_delete.delete_clerk_user", lambda cid: called.append(cid))
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(clerk_id, "r2@example.com", False)
    try:
        response = client.delete("/api/account")
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert response.status_code == 204, response.text
    assert called == [clerk_id]
    assert storage.list_prefix(f"{clerk_id}/") == []


def test_r2_storage_failure_is_a_portuguese_502_and_retry_finishes(
    client: TestClient, db: Session, r2, monkeypatch
):
    storage, s3 = r2
    clerk_id = f"user_{uuid.uuid4().hex[:8]}"
    _seed(db, s3, clerk_id)
    called = []
    original = storage.delete_prefix
    calls = {"n": 0}

    def flaky(prefix):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("r2 down")
        return original(prefix)

    monkeypatch.setattr(storage, "delete_prefix", flaky)
    monkeypatch.setattr(get_settings(), "clerk_secret_key", "sk_test_fixture")
    monkeypatch.setattr("app.services.account_delete.delete_clerk_user", lambda cid: called.append(cid))
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(clerk_id, "r2@example.com", False)
    try:
        first = client.delete("/api/account")
        assert first.status_code == 502
        assert first.json()["detail"] == "A eliminação ficou a meio. Tente novamente para terminar."
        assert "unexpected" not in first.text.lower()
        assert s3.get_object(Bucket="invoflow-test", Key=f"{clerk_id}/doc.bin")["Body"].read() == b"doc"
        second = client.delete("/api/account")
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert second.status_code == 204, second.text
    assert called == [clerk_id]
    assert storage.list_prefix(f"{clerk_id}/") == []
