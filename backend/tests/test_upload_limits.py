"""Upload size is enforced on the presigned PUT, on confirm, and on every read."""

import asyncio
import io
import threading
import time
import uuid
import zipfile
from datetime import date
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from moto import mock_aws
from PIL import Image
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.documents import FILE_SIZE_MISMATCH_DETAIL, HIDDEN_KEY_DETAIL
from app.main import app
from app.models.document import Document
from app.models.user import User
from app.services.account_export import AccountExportService
from app.services.export import ExportService
from app.services.processing import _read_into
from app.services.storage import MAX_FILE_SIZE, StoredObjectTooLarge, file_too_large_detail, get_storage_service
from app.services.uploads import prepare_upload

_JPEG = b"\xff\xd8\xff\xd9"


def _headers(name: str = "size") -> dict:
    user_id = f"test-user-{name}-{uuid.uuid4().hex[:8]}"
    return {"X-Mock-User-Id": user_id, "X-Mock-User-Email": f"{user_id}@example.com"}


def _signed_headers(url: str) -> list[str]:
    query = parse_qs(urlparse(url).query)
    return query["X-Amz-SignedHeaders"][0].split(";")


def _signature(url: str) -> tuple[str, str]:
    query = parse_qs(urlparse(url).query)
    return query["X-Amz-Date"][0], query["X-Amz-Signature"][0]


@pytest.fixture
def r2(monkeypatch):
    import boto3
    from botocore.config import Config

    with mock_aws():
        # The app signs with SigV4. A SigV2 client drops Content-Length from the URL.
        client = boto3.client("s3", region_name="us-east-1", config=Config(signature_version="s3v4"))
        client.create_bucket(Bucket="invoflow-test")
        storage = get_storage_service()
        monkeypatch.setattr(storage, "mock_mode", False)
        monkeypatch.setattr(storage, "s3_client", client)
        monkeypatch.setattr(storage, "bucket_name", "invoflow-test")
        yield storage, client


def test_the_r2_client_signs_with_sigv4(monkeypatch):
    """SigV2 presigns omit Content-Length. The app client must be SigV4."""
    captured = {}

    def fake_client(*_args, **kwargs):
        captured.update(kwargs)

        class Client:
            pass

        return Client()

    monkeypatch.setattr("app.services.storage.settings.storage_mock_mode", False)
    monkeypatch.setattr("boto3.client", fake_client)
    from app.services.storage import StorageService

    StorageService()
    assert captured["config"].signature_version == "s3v4"


def test_upload_url_rejects_a_declared_size_over_the_cap(client: TestClient):
    response = client.post(
        "/api/documents/upload-url",
        headers=_headers(),
        json={
            "filename": "huge.jpg",
            "content_type": "image/jpeg",
            "file_size": MAX_FILE_SIZE + 1,
        },
    )
    assert response.status_code == 413
    assert response.json()["detail"] == "File size exceeds maximum allowed size of 10MB"


def test_upload_url_accepts_exactly_ten_mebibytes_and_rejects_one_more(client: TestClient):
    """B4: `>=` would refuse a file of exactly 10 MiB."""
    headers = _headers("boundary")
    exact = client.post(
        "/api/documents/upload-url",
        headers=headers,
        json={
            "filename": "exact.jpg",
            "content_type": "image/jpeg",
            "file_size": MAX_FILE_SIZE,
        },
    )
    assert exact.status_code == 200, exact.text
    over = client.post(
        "/api/documents/upload-url",
        headers=headers,
        json={
            "filename": "over.jpg",
            "content_type": "image/jpeg",
            "file_size": MAX_FILE_SIZE + 1,
        },
    )
    assert over.status_code == 413
    assert over.json()["detail"] == file_too_large_detail()


def test_upload_url_schema_defaults_to_five_minutes():
    """T4: the field default is 300. The route always passes expires_in, so this is the only check."""
    from app.schemas.document import UploadUrlResponse

    issued = UploadUrlResponse(upload_url="https://example.test/put", storage_key="user/a.jpg")
    assert issued.expires_in == 300
    assert UploadUrlResponse.model_fields["expires_in"].default == 300


def test_presign_signs_content_length(client: TestClient, r2):
    storage, _s3 = r2
    headers = _headers("presign")
    issued = client.post(
        "/api/documents/upload-url",
        headers=headers,
        json={"filename": "recibo.jpg", "content_type": "image/jpeg", "file_size": 1000},
    )
    assert issued.status_code == 200, issued.text
    signed = _signed_headers(issued.json()["upload_url"])
    # T7: dropping ContentType leaves content-type out of X-Amz-SignedHeaders.
    assert "content-length" in signed
    assert "content-type" in signed

    key = f"{headers['X-Mock-User-Id']}/same.jpg"
    first = second = ""
    for _ in range(5):
        first = storage.get_upload_url(key, "image/jpeg", content_length=1000)
        second = storage.get_upload_url(key, "image/jpeg", content_length=1001)
        if _signature(first)[0] == _signature(second)[0]:
            break
    assert "content-length" in _signed_headers(first)
    assert "content-type" in _signed_headers(first)
    assert "content-length" in _signed_headers(second)
    assert "content-type" in _signed_headers(second)
    assert _signature(first)[0] == _signature(second)[0]
    assert _signature(first)[1] != _signature(second)[1]
    with pytest.raises(ValueError):
        storage.get_upload_url(key, "image/jpeg")

    jpeg = storage.get_upload_url(key, "image/jpeg", content_length=1000)
    pdf = storage.get_upload_url(key, "application/pdf", content_length=1000)
    if _signature(jpeg)[0] == _signature(pdf)[0]:
        assert _signature(jpeg)[1] != _signature(pdf)[1]


def test_a_different_body_length_does_not_match_the_presigned_signature(r2):
    """R2 recomputes the signature from the Content-Length it receives. A different length does not match."""
    from datetime import datetime
    from botocore.auth import S3SigV4QueryAuth
    from botocore.awsrequest import AWSRequest
    import botocore.auth as auth

    storage, s3 = r2
    url = storage.get_upload_url("user/a.jpg", "image/jpeg", content_length=4)
    query = parse_qs(urlparse(url).query)
    frozen = datetime.strptime(query["X-Amz-Date"][0], "%Y%m%dT%H%M%SZ")
    real_datetime = auth.datetime

    class _Frozen:
        @staticmethod
        def utcnow():
            return frozen

    class _DatetimeModule:
        datetime = _Frozen

    auth.datetime = _DatetimeModule
    try:
        creds = s3._request_signer._credentials.get_frozen_credentials()
        parts = urlparse(url)

        def resign(content_length: int) -> str:
            request = AWSRequest(
                method="PUT",
                url=f"{parts.scheme}://{parts.netloc}{parts.path}",
                headers={"Content-Type": "image/jpeg", "Content-Length": str(content_length)},
            )
            S3SigV4QueryAuth(creds, "s3", "us-east-1", expires=300).add_auth(request)
            return parse_qs(urlparse(request.url).query)["X-Amz-Signature"][0]

        signed = query["X-Amz-Signature"][0]
        assert resign(4) == signed
        assert resign(5) != signed
    finally:
        auth.datetime = real_datetime


def test_confirm_rejects_and_deletes_an_oversized_object(client: TestClient, db: Session, r2, monkeypatch):
    storage, s3 = r2
    monkeypatch.setattr("app.services.storage.MAX_FILE_SIZE", 8)
    headers = _headers("over")
    key = f"{headers['X-Mock-User-Id']}/big.jpg"
    s3.put_object(Bucket="invoflow-test", Key=key, Body=b"012345678")
    reads = []
    real_get = s3.get_object

    def spy_get(**kwargs):
        reads.append(kwargs)
        return real_get(**kwargs)

    monkeypatch.setattr(s3, "get_object", spy_get)

    response = client.post(
        "/api/documents",
        headers=headers,
        json={
            "storage_key": key,
            "original_filename": "big.jpg",
            "mime_type": "image/jpeg",
            "file_size": 4,
        },
    )
    assert response.status_code == 413, response.text
    assert response.json()["detail"] == file_too_large_detail()
    assert reads == []
    listed = s3.list_objects_v2(Bucket="invoflow-test", Prefix=key)
    assert listed.get("Contents") in (None, [])
    assert db.query(Document).filter(Document.storage_key == key).count() == 0
    assert storage.content_length(key) is None


def test_confirm_rejects_and_deletes_a_lying_file_size(client: TestClient, db: Session, r2):
    _storage, s3 = r2
    headers = _headers("lie")
    key = f"{headers['X-Mock-User-Id']}/lie.jpg"
    s3.put_object(Bucket="invoflow-test", Key=key, Body=b"abcd")

    response = client.post(
        "/api/documents",
        headers=headers,
        json={
            "storage_key": key,
            "original_filename": "lie.jpg",
            "mime_type": "image/jpeg",
            "file_size": 1000,
        },
    )
    assert response.status_code == 400, response.text
    assert response.json()["detail"] == FILE_SIZE_MISMATCH_DETAIL
    listed = s3.list_objects_v2(Bucket="invoflow-test", Prefix=key)
    assert listed.get("Contents") in (None, [])
    assert db.query(Document).filter(Document.storage_key == key).count() == 0


def test_confirm_stores_the_object_size(client: TestClient, r2):
    _storage, s3 = r2
    headers = _headers("real")
    key = f"{headers['X-Mock-User-Id']}/ok.jpg"
    s3.put_object(Bucket="invoflow-test", Key=key, Body=_JPEG, ContentType="image/jpeg")
    response = client.post(
        "/api/documents",
        headers=headers,
        json={
            "storage_key": key,
            "original_filename": "ok.jpg",
            "mime_type": "image/jpeg",
            "file_size": len(_JPEG),
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["file_size"] == len(_JPEG)


def test_get_file_refuses_an_oversized_object_without_reading_it(r2, monkeypatch):
    storage, s3 = r2
    monkeypatch.setattr("app.services.storage.MAX_FILE_SIZE", 8)
    key = "user_r2/big.bin"
    s3.put_object(Bucket="invoflow-test", Key=key, Body=b"0123456789")
    reads = []

    def spy_get(**kwargs):
        reads.append(kwargs)
        raise AssertionError("get_object was called")

    monkeypatch.setattr(s3, "get_object", spy_get)
    with pytest.raises(StoredObjectTooLarge) as raised:
        storage.get_file(key)
    assert raised.value.size == 10
    assert reads == []


def test_get_file_reads_with_a_byte_cap(monkeypatch):
    storage = get_storage_service()
    body_reads: list[int | None] = []

    class Body:
        def read(self, amt=None):
            body_reads.append(amt)
            if amt is None:
                return b"x" * (MAX_FILE_SIZE + 50)
            return b"xyz"[:amt]

        def close(self):
            return None

    class Client:
        def __init__(self):
            self.kwargs = {}

        def head_object(self, **kwargs):
            return {"ContentLength": 3}

        def get_object(self, **kwargs):
            self.kwargs = kwargs
            return {"Body": Body()}

    client = Client()
    monkeypatch.setattr(storage, "mock_mode", False)
    monkeypatch.setattr(storage, "s3_client", client)
    monkeypatch.setattr(storage, "bucket_name", "invoflow-test")

    assert storage.get_file("user/small.jpg") == b"xyz"
    assert client.kwargs["Range"] == f"bytes=0-{MAX_FILE_SIZE}"
    assert body_reads
    assert all(amt is not None and amt <= MAX_FILE_SIZE + 1 for amt in body_reads)


def test_export_streams_an_oversized_object_and_ocr_does_not(db: Session, r2, monkeypatch):
    storage, s3 = r2
    monkeypatch.setattr("app.services.storage.MAX_FILE_SIZE", 8)
    key = "user_r2/export.bin"
    payload = b"0123456789"
    s3.put_object(Bucket="invoflow-test", Key=key, Body=payload)
    user = User(clerk_id="user_r2", email="r2@example.com")
    db.add(user)
    db.commit()
    document = Document(
        user_id=user.id,
        storage_key=key,
        original_filename="export.bin",
        mime_type="application/octet-stream",
        status="ready",
        document_type="FT",
        vendor_name="Mercado",
        document_date=date(2026, 9, 15),
        net_amount=Decimal("10.00"),
        vat_amount=Decimal("2.30"),
        gross_amount=Decimal("12.30"),
    )
    db.add(document)
    db.commit()

    archive_bytes, _name = ExportService().generate_export(db, user.id, [document], "2026-09")
    archive = zipfile.ZipFile(io.BytesIO(archive_bytes))
    originals = [name for name in archive.namelist() if name.startswith("receipts/")]
    assert originals
    assert archive.read(originals[0]) == payload

    account_bytes, _account_name = AccountExportService().build(db, user)
    account = zipfile.ZipFile(io.BytesIO(account_bytes))
    owned = [name for name in account.namelist() if name.startswith("ficheiros/")]
    assert owned
    assert account.read(owned[0]) == payload

    reads = []
    real_get = s3.get_object

    def spy_get(**kwargs):
        reads.append(kwargs)
        return real_get(**kwargs)

    monkeypatch.setattr(s3, "get_object", spy_get)
    with pytest.raises(StoredObjectTooLarge):
        asyncio.run(_read_into(lambda: db, document.id, key, document.mime_type))
    assert reads == []


def test_confirming_one_key_three_times_keeps_a_single_row(client: TestClient, db: Session):
    headers = _headers("dup")
    storage = get_storage_service()
    key = f"{headers['X-Mock-User-Id']}/once.jpg"
    assert client.put(storage.get_upload_url(key, "image/jpeg"), content=_JPEG).status_code == 200
    body = {
        "storage_key": key,
        "original_filename": "once.jpg",
        "mime_type": "image/jpeg",
        "file_size": len(_JPEG),
    }
    first = client.post("/api/documents", headers=headers, json=body)
    second = client.post("/api/documents", headers=headers, json=body)
    third = client.post("/api/documents", headers=headers, json=body)
    assert first.status_code == 201, first.text
    assert second.status_code == 200, second.text
    assert third.status_code == 200, third.text
    assert first.json()["id"] == second.json()["id"] == third.json()["id"]
    rows = db.query(Document).filter(Document.storage_key == key, Document.deleted_at.is_(None)).all()
    assert len(rows) == 1


def test_a_hidden_receipt_does_not_block_a_new_row_for_the_same_key(client: TestClient, db: Session):
    headers = _headers("hide")
    storage = get_storage_service()
    key = f"{headers['X-Mock-User-Id']}/again.jpg"
    assert client.put(storage.get_upload_url(key, "image/jpeg"), content=_JPEG).status_code == 200
    body = {
        "storage_key": key,
        "original_filename": "again.jpg",
        "mime_type": "image/jpeg",
        "file_size": len(_JPEG),
    }
    created = client.post("/api/documents", headers=headers, json=body)
    assert created.status_code == 201, created.text
    stored = db.get(Document, created.json()["id"])
    stored.deleted_at = stored.created_at
    db.commit()

    user = db.get(User, stored.user_id)
    duplicate = Document(
        user_id=user.id,
        storage_key=key,
        original_filename="again.jpg",
        mime_type="image/jpeg",
        status="ready",
    )
    db.add(duplicate)
    db.commit()
    live = db.query(Document).filter(Document.storage_key == key, Document.deleted_at.is_(None)).all()
    assert len(live) == 1

    db.add(
        Document(
            user_id=user.id,
            storage_key=key,
            original_filename="third.jpg",
            mime_type="image/jpeg",
            status="ready",
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()

    # e-Fatura rows reuse a source key when a second invoice is stored.
    shared = f"efatura/{user.id}/doc:1:FT:ft a/5"
    db.add(
        Document(
            user_id=user.id,
            storage_key=shared,
            original_filename="a.efatura",
            mime_type="application/vnd.invoflow.efatura+json",
            status="needs_review",
        )
    )
    db.commit()
    db.add(
        Document(
            user_id=user.id,
            storage_key=shared,
            original_filename="b.efatura",
            mime_type="application/vnd.invoflow.efatura+json",
            status="needs_review",
        )
    )
    db.commit()


def _photo() -> tuple[bytes, bytes]:
    """A real receipt image, saved as a JPEG that prepare_upload re-encodes."""
    source = Path(__file__).parent / "fixtures" / "sbento.png"
    image = Image.open(source).convert("RGB")
    output = io.BytesIO()
    image.save(output, format="JPEG", quality=40)
    original = output.getvalue()
    prepared = prepare_upload(original)
    assert prepared is not None
    assert prepared != original
    assert len(prepared) != len(original)
    return original, prepared


def _confirm_body(key: str, size: int) -> dict:
    return {
        "storage_key": key,
        "original_filename": "recibo.jpg",
        "mime_type": "image/jpeg",
        "file_size": size,
    }


def test_confirming_a_reencoded_jpeg_again_keeps_the_file(client: TestClient, db: Session):
    """D1: without the live-row return, the second confirm sees the new size and deletes the file."""
    original, prepared = _photo()
    headers = _headers("reencode")
    storage = get_storage_service()
    key = f"{headers['X-Mock-User-Id']}/recibo.jpg"
    assert client.put(storage.get_upload_url(key, "image/jpeg"), content=original).status_code == 200
    body = _confirm_body(key, len(original))
    first = client.post("/api/documents", headers=headers, json=body)
    second = client.post("/api/documents", headers=headers, json=body)
    assert first.status_code == 201, first.text
    assert second.status_code == 200, second.text
    assert first.json()["id"] == second.json()["id"]
    assert first.json()["file_size"] == len(prepared)
    assert first.json()["file_size"] != len(original)
    assert storage.get_file(key) == prepared
    rows = db.query(Document).filter(Document.storage_key == key).all()
    assert len(rows) == 1
    assert rows[0].deleted_at is None


def test_overlapping_confirms_of_a_reencoded_jpeg_keep_the_file(monkeypatch):
    """Two confirms share the key. The first re-encodes before it commits; the second must not delete it."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import QueuePool

    from app.core.database import Base, get_db

    original, prepared = _photo()
    headers = _headers("overlap")
    storage = get_storage_service()
    key = f"{headers['X-Mock-User-Id']}/recibo.jpg"
    engine = create_engine(
        "sqlite:///file:confirm-overlap?mode=memory&cache=shared&uri=true",
        connect_args={"check_same_thread": False},
        pool_size=4,
        max_overflow=4,
        poolclass=QueuePool,
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)

    def override():
        session = sessions()
        try:
            yield session
        finally:
            session.close()

    previous = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = override
    import app.api.documents as documents_api

    # SQLite holds a write lock for the whole transaction, which hides this race.
    # Committing after the lookup is what Postgres already does for a reader, and
    # it is what lets the second confirm reach the object while the first replaces it.
    real_live = documents_api._live_document
    real_keys = documents_api._documents_for_key

    def release_live(session, user_id, storage_key):
        found = real_live(session, user_id, storage_key)
        session.commit()
        return found

    def release_keys(session, user_id, storage_key):
        found = real_keys(session, user_id, storage_key)
        session.commit()
        return found

    monkeypatch.setattr(documents_api, "_live_document", release_live)
    monkeypatch.setattr(documents_api, "_documents_for_key", release_keys)
    real_replace = storage.replace_file

    def replace_then_wait(storage_key, content):
        real_replace(storage_key, content)
        if storage_key == key:
            time.sleep(0.3)

    monkeypatch.setattr(storage, "replace_file", replace_then_wait)
    try:
        ready = sessions()
        ready.add(User(clerk_id=headers["X-Mock-User-Id"], email=headers["X-Mock-User-Email"]))
        ready.commit()
        ready.close()
        with TestClient(app) as setup:
            assert setup.put(storage.get_upload_url(key, "image/jpeg"), content=original).status_code == 200
        body = _confirm_body(key, len(original))
        barrier = threading.Barrier(2)
        results: list[tuple[int, str]] = []

        def confirm() -> None:
            with TestClient(app) as local:
                barrier.wait(timeout=10)
                response = local.post("/api/documents", headers=headers, json=body)
            results.append((response.status_code, response.text))

        threads = [threading.Thread(target=confirm) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        assert all(not thread.is_alive() for thread in threads)
        assert sorted(status for status, _text in results) == [200, 201], results
        assert storage.get_file(key) == prepared
        check = sessions()
        try:
            live = (
                check.query(Document)
                .filter(Document.storage_key == key, Document.deleted_at.is_(None))
                .all()
            )
            assert len(live) == 1
        finally:
            check.close()
    finally:
        if previous is not None:
            app.dependency_overrides[get_db] = previous
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_confirming_a_hidden_reencoded_jpeg_keeps_the_file(client: TestClient, db: Session):
    """D3: a lookup that ignores deleted_at returns the hidden row instead of leaving the file alone."""
    original, prepared = _photo()
    headers = _headers("hidden")
    storage = get_storage_service()
    key = f"{headers['X-Mock-User-Id']}/recibo.jpg"
    assert client.put(storage.get_upload_url(key, "image/jpeg"), content=original).status_code == 200
    body = _confirm_body(key, len(original))
    created = client.post("/api/documents", headers=headers, json=body)
    assert created.status_code == 201, created.text
    stored = db.get(Document, created.json()["id"])
    stored.deleted_at = stored.created_at
    db.commit()

    again = client.post("/api/documents", headers=headers, json=body)
    assert again.status_code == 409, again.text
    assert again.json()["detail"] == HIDDEN_KEY_DETAIL
    assert storage.get_file(key) == prepared
    rows = db.query(Document).filter(Document.storage_key == key).all()
    assert len(rows) == 1
    assert rows[0].deleted_at is not None


def test_a_lost_confirm_race_returns_the_existing_row(client: TestClient, db: Session, monkeypatch):
    """D2: without the IntegrityError handler the lost insert is a 500."""
    import app.api.documents as documents_api

    headers = _headers("race")
    storage = get_storage_service()
    key = f"{headers['X-Mock-User-Id']}/race.jpg"
    assert client.put(storage.get_upload_url(key, "image/jpeg"), content=_JPEG).status_code == 200
    body = _confirm_body(key, len(_JPEG))
    body["original_filename"] = "race.jpg"
    first = client.post("/api/documents", headers=headers, json=body)
    assert first.status_code == 201, first.text

    live_calls = {"n": 0}
    key_calls = {"n": 0}
    real_live = documents_api._live_document
    real_keys = documents_api._documents_for_key

    def miss_live(session, user_id, storage_key):
        live_calls["n"] += 1
        if live_calls["n"] == 1:
            return None
        return real_live(session, user_id, storage_key)

    def miss_keys(session, user_id, storage_key):
        key_calls["n"] += 1
        if key_calls["n"] == 1:
            return []
        return real_keys(session, user_id, storage_key)

    monkeypatch.setattr(documents_api, "_live_document", miss_live)
    monkeypatch.setattr(documents_api, "_documents_for_key", miss_keys)
    second = client.post("/api/documents", headers=headers, json=body)
    assert second.status_code == 200, second.text
    assert second.json()["id"] == first.json()["id"]
    assert storage.get_file(key) == _JPEG


def test_storage_presign_refuses_a_length_over_the_cap(r2):
    """B3: the route check is not the only cap. The presign itself refuses."""
    storage, _s3 = r2
    key = "user_r2/cap.jpg"
    with pytest.raises(ValueError):
        storage.get_upload_url(key, "image/jpeg", content_length=MAX_FILE_SIZE + 1)
    url = storage.get_upload_url(key, "image/jpeg", content_length=MAX_FILE_SIZE)
    assert "content-length" in _signed_headers(url)


def test_a_capped_read_longer_than_the_cap_is_refused(monkeypatch):
    """B12: dropping the length check returns the extra byte."""
    storage = get_storage_service()

    class Body:
        def read(self, amt=None):
            return b"x" * (MAX_FILE_SIZE + 1)

        def close(self):
            return None

    class Client:
        def head_object(self, **kwargs):
            return {"ContentLength": MAX_FILE_SIZE}

        def get_object(self, **kwargs):
            return {"Body": Body()}

    monkeypatch.setattr(storage, "mock_mode", False)
    monkeypatch.setattr(storage, "s3_client", Client())
    monkeypatch.setattr(storage, "bucket_name", "invoflow-test")
    with pytest.raises(StoredObjectTooLarge):
        storage.get_file("user/over.jpg")


def test_mock_read_passes_a_bounded_length(monkeypatch):
    """B17: read() with no limit pulls the whole object."""
    storage = get_storage_service()
    key = f"user_cap/{uuid.uuid4().hex}.bin"
    storage.save_file_mock(key, b"abc")
    reads: list = []
    real_open = Path.open

    def wrapped(self, *args, **kwargs):
        handle = real_open(self, *args, **kwargs)
        if not str(self).endswith(key.split("/")[-1]):
            return handle
        real_read = handle.read

        def read(amt=-1):
            reads.append(amt)
            return real_read(amt)

        handle.read = read
        return handle

    monkeypatch.setattr(Path, "open", wrapped)
    assert storage.get_file(key) == b"abc"
    assert reads
    assert all(isinstance(amt, int) and 0 <= amt <= MAX_FILE_SIZE + 1 for amt in reads)


def test_confirm_rejects_a_prepared_file_over_the_cap(client: TestClient, db: Session, monkeypatch):
    """B16: without the prepared-size check the re-encoded object is stored."""
    monkeypatch.setattr(
        "app.api.documents.prepare_upload",
        lambda content: b"x" * (MAX_FILE_SIZE + 1),
    )
    headers = _headers("prepared")
    storage = get_storage_service()
    key = f"{headers['X-Mock-User-Id']}/prepared.jpg"
    assert client.put(storage.get_upload_url(key, "image/jpeg"), content=_JPEG).status_code == 200
    response = client.post("/api/documents", headers=headers, json=_confirm_body(key, len(_JPEG)))
    assert response.status_code == 413, response.text
    assert db.query(Document).filter(Document.storage_key == key).count() == 0
    assert storage.get_file(key) is None


def test_copy_object_streams_in_chunks(monkeypatch):
    storage = get_storage_service()
    payload = b"z" * (64 * 1024 + 10)
    reads: list = []

    class Body:
        def __init__(self):
            self.offset = 0

        def read(self, amt=None):
            reads.append(amt)
            if amt is None:
                amt = len(payload)
            chunk = payload[self.offset : self.offset + amt]
            self.offset += len(chunk)
            return chunk

        def close(self):
            return None

    class Client:
        def get_object(self, **kwargs):
            return {"Body": Body()}

    monkeypatch.setattr(storage, "mock_mode", False)
    monkeypatch.setattr(storage, "s3_client", Client())
    monkeypatch.setattr(storage, "bucket_name", "invoflow-test")
    dest = io.BytesIO()
    assert storage.copy_object("user/big.bin", dest) is True
    assert dest.getvalue() == payload
    assert reads
    assert all(isinstance(amt, int) and amt <= 64 * 1024 for amt in reads)
