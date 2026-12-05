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


def test_list_prefix_follows_the_continuation_token(r2, monkeypatch):
    storage, _client = r2

    class Paging:
        def list_objects_v2(self, **kwargs):
            if kwargs.get("ContinuationToken") == "next":
                return {"Contents": [{"Key": "user_r2/b.txt"}], "IsTruncated": False}
            return {
                "Contents": [{"Key": "user_r2/a.txt"}],
                "IsTruncated": True,
                "NextContinuationToken": "next",
            }

    monkeypatch.setattr(storage, "s3_client", Paging())
    assert set(storage.list_prefix("user_r2/")) == {"user_r2/a.txt", "user_r2/b.txt"}


def test_a_head_error_keeps_the_erase_from_calling_clerk(r2, monkeypatch):
    from botocore.exceptions import ClientError

    from app.services.account_delete import AccountEraseError, _finish_files_and_clerk

    storage, client = r2
    client.put_object(Bucket="invoflow-test", Key="user_r2/a.txt", Body=b"a")

    def deny(**_kwargs):
        raise ClientError({"Error": {"Code": "AccessDenied", "Message": "no"}}, "DeleteObject")

    def head_fails(**_kwargs):
        raise ClientError({"Error": {"Code": "500", "Message": "down"}}, "HeadObject")

    monkeypatch.setattr(storage.s3_client, "delete_object", deny)
    monkeypatch.setattr(storage.s3_client, "head_object", head_fails)
    called = []
    monkeypatch.setattr("app.services.account_delete.delete_clerk_user", lambda cid: called.append(cid))
    with pytest.raises(AccountEraseError) as raised:
        _finish_files_and_clerk("user_r2", delete_clerk=True)
    assert raised.value.code == "files_failed"
    assert called == []


def test_r2_erase_removes_an_unconfirmed_upload_and_refuses_the_old_url(
    client: TestClient, r2, monkeypatch
):
    """D-5r: a presigned upload that was never confirmed, or that arrives after erase, leaves nothing."""
    storage, s3 = r2
    clerk_id = f"user_{uuid.uuid4().hex[:8]}"
    monkeypatch.setattr(get_settings(), "clerk_secret_key", "sk_test_fixture")
    monkeypatch.setattr("app.services.account_delete.delete_clerk_user", lambda cid: None)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(clerk_id, "r2@example.com", False)
    try:
        issued = client.post(
            "/api/documents/upload-url",
            json={"filename": "tarde.jpg", "content_type": "image/jpeg"},
        )
        assert issued.status_code == 200, issued.text
        body = issued.json()
        assert body["upload_url"].startswith("/api/files/mock-upload/")
        assert "r2.cloudflarestorage.com" not in body["upload_url"]
        key = body["storage_key"]
        assert key.startswith(f"{clerk_id}/")
        stored = client.put(body["upload_url"], content=b"orphan-bytes")
        assert stored.status_code == 200, stored.text
        assert s3.get_object(Bucket="invoflow-test", Key=key)["Body"].read() == b"orphan-bytes"

        later = client.post(
            "/api/documents/upload-url",
            json={"filename": "depois.jpg", "content_type": "image/jpeg"},
        )
        assert later.status_code == 200, later.text

        deleted = client.delete("/api/account")
        assert deleted.status_code == 204, deleted.text
        assert storage.list_prefix(f"{clerk_id}/") == []

        refused = client.put(later.json()["upload_url"], content=b"late")
        assert refused.status_code == 410
        assert refused.json()["detail"] == "A sua conta foi eliminada."
        assert storage.list_prefix(f"{clerk_id}/") == []
        listed = s3.list_objects_v2(Bucket="invoflow-test", Prefix=f"{clerk_id}/")
        assert listed.get("Contents") in (None, [])
    finally:
        app.dependency_overrides.pop(get_current_user, None)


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
