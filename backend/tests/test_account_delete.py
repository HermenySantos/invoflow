"""DELETE /api/account erases one account and leaves every other account alone."""

import uuid
from datetime import datetime

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.audit_log import AuditLog
from app.models.document import Document
from app.models.efatura import EfaturaLink, EfaturaSubject
from app.models.user import User
from app.models.vat_sales import VatSalesEntry
from app.services.account_delete import AccountEraseError, delete_clerk_user, erase_account
from app.services.audit import log_document_create
from app.services.storage import get_storage_service
from tests.test_account_export import _headers, _receipt, _vat


def test_erase_removes_documents_files_rows_and_not_the_other_account(
    client: TestClient, db: Session, monkeypatch
):
    called = {"clerk": 0}

    def forbid_clerk(*_args, **_kwargs):
        called["clerk"] += 1
        raise AssertionError("demo erase must not call Clerk")

    monkeypatch.setattr(httpx, "delete", forbid_clerk)
    owner = _headers("owner")
    other = _headers("other")
    kept = _receipt(client, other, (1, 2, 3), "Fica")
    gone = _receipt(client, owner, (4, 5, 6), "Apagar")
    _vat(client, owner, 1, "10.00", "notas")

    owner_row = db.query(User).filter(User.clerk_id == owner["X-Mock-User-Id"]).one()
    hidden = Document(
        user_id=owner_row.id,
        storage_key=f"{owner_row.clerk_id}/hidden.jpg",
        original_filename="hidden.jpg",
        mime_type="image/jpeg",
        status="ready",
        deleted_at=datetime.utcnow(),
    )
    db.add(hidden)
    get_storage_service().save_file_mock(hidden.storage_key, b"hidden-bytes")
    forged = Document(
        user_id=owner_row.id,
        storage_key=kept["key"],
        original_filename="forjado.jpg",
        mime_type="image/jpeg",
        status="ready",
    )
    db.add(forged)
    db.add(EfaturaSubject(user_id=owner_row.id, taxpayer_nif="123456789"))
    db.add(
        EfaturaLink(
            user_id=owner_row.id,
            source_key=f"src-{uuid.uuid4().hex[:8]}",
            role="purchase",
            outcome="imported",
            document_id=gone["id"],
            fiscal_status="N",
            payload_json="{}",
        )
    )
    log_document_create(db, document_id=gone["id"], user_id=owner_row.id)
    db.commit()
    owner_id = owner_row.id
    hidden_key = hidden.storage_key
    stray_key = f"{owner_row.clerk_id}/extra/stray.bin"
    get_storage_service().save_file_mock(stray_key, b"stray")
    gone_key = gone["key"]
    kept_id = kept["id"]
    kept_key = kept["key"]
    kept_content = kept["content"]

    response = client.delete("/api/account", headers=owner)
    assert response.status_code == 204, response.text
    assert called["clerk"] == 0
    db.expire_all()

    assert db.query(User).filter(User.clerk_id == owner["X-Mock-User-Id"]).one_or_none() is None
    assert db.query(Document).filter(Document.user_id == owner_id).count() == 0
    assert db.query(VatSalesEntry).filter(VatSalesEntry.user_id == owner_id).count() == 0
    assert db.query(EfaturaSubject).filter(EfaturaSubject.user_id == owner_id).count() == 0
    assert db.query(EfaturaLink).filter(EfaturaLink.user_id == owner_id).count() == 0
    assert db.query(AuditLog).filter(AuditLog.user_id == owner_id).count() == 0
    assert get_storage_service().get_file(gone_key) is None
    assert get_storage_service().get_file(hidden_key) is None
    assert get_storage_service().get_file(stray_key) is None
    assert get_storage_service().get_file(kept_key) == kept_content
    assert db.query(User).filter(User.clerk_id == other["X-Mock-User-Id"]).one() is not None
    assert db.get(Document, kept_id) is not None


def test_file_delete_failure_is_partial_and_a_retry_finishes_it(
    client: TestClient, db: Session, monkeypatch
):
    headers = _headers("keep")
    doc = _receipt(client, headers, (9, 9, 9), "Fica")
    storage = get_storage_service()
    original = storage.delete_prefix
    calls = {"n": 0}

    def flaky(prefix):
        calls["n"] += 1
        if calls["n"] == 1:
            return [prefix + "stuck"]
        return original(prefix)

    monkeypatch.setattr(storage, "delete_prefix", flaky)

    response = client.delete("/api/account", headers=headers)

    assert response.status_code == 502
    assert response.json()["detail"] == "A eliminação ficou a meio. Tente novamente para terminar."
    assert "mantém-se" not in response.json()["detail"]
    db.expire_all()
    assert db.query(User).filter(User.clerk_id == headers["X-Mock-User-Id"]).one_or_none() is None
    assert get_storage_service().get_file(doc["key"]) == doc["content"]

    finished = client.delete("/api/account", headers=headers)
    assert finished.status_code == 204
    assert get_storage_service().get_file(doc["key"]) is None
    listed = client.get("/api/documents", headers=headers)
    assert listed.status_code == 410
    assert db.query(User).filter(User.clerk_id == headers["X-Mock-User-Id"]).count() == 0


def test_account_delete_is_rate_limited_per_user(client: TestClient):
    headers = _headers("limite")
    codes = [client.delete("/api/account", headers=headers).status_code for _ in range(4)]
    assert codes == [204, 204, 204, 429]
    assert client.delete("/api/account", headers=_headers("outro")).status_code == 204


def test_clerk_delete_uses_the_secret_and_treats_404_as_gone(monkeypatch):
    monkeypatch.setattr(get_settings(), "clerk_secret_key", "sk_test_fixture")
    seen = {}

    class Response:
        status_code = 404

    def fake_delete(url, headers, timeout):
        seen["url"] = url
        seen["authorization"] = headers["Authorization"]
        seen["timeout"] = timeout
        return Response()

    monkeypatch.setattr(httpx, "delete", fake_delete)
    delete_clerk_user("user_abc")
    assert seen["url"] == "https://api.clerk.com/v1/users/user_abc"
    assert seen["authorization"] == "Bearer sk_test_fixture"
    assert seen["timeout"] == 20.0


def test_clerk_delete_failure_is_an_error(monkeypatch):
    monkeypatch.setattr(get_settings(), "clerk_secret_key", "sk_test_fixture")

    class Response:
        status_code = 500

    monkeypatch.setattr(httpx, "delete", lambda *args, **kwargs: Response())
    with pytest.raises(AccountEraseError) as raised:
        delete_clerk_user("user_abc")
    assert raised.value.code == "clerk_failed"


def test_ready_document_without_a_category_says_the_category_is_still_missing():
    from app.services.validation import validate_document, validate_period_documents

    document = Document(
        id="doc-ready",
        user_id="user-1",
        status="ready",
        storage_key="user-1/r.jpg",
        original_filename="r.jpg",
        mime_type="image/jpeg",
        vendor_name="Cafe Exemplo Lda",
        expense_category=None,
    )
    period = validate_period_documents(None, "user-1", [document])
    message = next(item["message"] for item in period if item["code"] == "uncategorized_documents")
    assert message == (
        "1 documento ainda sem categoria de despesa. "
        "Confirmar o documento não atribui a categoria."
    )
    second = Document(
        id="doc-ready-2",
        user_id="user-1",
        status="ready",
        storage_key="user-1/s.jpg",
        original_filename="s.jpg",
        mime_type="image/jpeg",
        vendor_name="Outra Loja",
        expense_category=None,
    )
    plural = validate_period_documents(None, "user-1", [document, second])
    plural_message = next(item["message"] for item in plural if item["code"] == "uncategorized_documents")
    assert plural_message == (
        "2 documentos ainda sem categoria de despesa. "
        "Confirmar os documentos não atribui a categoria."
    )
    assert "não atribui a categoria" in message
    single = next(item["message"] for item in validate_document(document) if item["code"] == "uncategorized")
    assert "ainda por escolher" in single


def test_deleted_token_cannot_ask_for_an_upload_url(client: TestClient):
    headers = _headers("upload-gone")
    _receipt(client, headers, (3, 3, 3), "Some")
    assert client.delete("/api/account", headers=headers).status_code == 204
    upload = client.post(
        "/api/documents/upload-url",
        json={"filename": "novo.jpg", "content_type": "image/jpeg", "file_size": 4},
        headers=headers,
    )
    assert upload.status_code == 410
    assert upload.json()["detail"] == "A sua conta foi eliminada."


def test_a_signed_upload_from_before_the_erase_is_refused(client: TestClient):
    headers = _headers("put-gone")
    issued = client.post(
        "/api/documents/upload-url",
        json={"filename": "tarde.jpg", "content_type": "image/jpeg", "file_size": 5},
        headers=headers,
    )
    assert issued.status_code == 200
    assert client.delete("/api/account", headers=headers).status_code == 204
    stored = client.put(issued.json()["upload_url"], content=b"tarde")
    assert stored.status_code == 410
    assert stored.json()["detail"] == "A sua conta foi eliminada."


def test_erase_calls_clerk_when_the_user_is_not_a_demo(client: TestClient, db: Session, monkeypatch):
    headers = _headers("clerkpath")
    _receipt(client, headers, (1, 1, 1), "Clerk")
    user = db.query(User).filter(User.clerk_id == headers["X-Mock-User-Id"]).one()
    called = []
    monkeypatch.setattr(get_settings(), "clerk_secret_key", "sk_test_fixture")
    monkeypatch.setattr(
        "app.services.account_delete.delete_clerk_user",
        lambda clerk_id: called.append(clerk_id),
    )
    erase_account(db, user, delete_clerk=True)
    assert called == [headers["X-Mock-User-Id"]]


def test_storage_race_returns_a_portuguese_error(client: TestClient, monkeypatch):
    headers = _headers("corrida")
    _receipt(client, headers, (2, 2, 2), "Corrida")

    def boom(_prefix):
        raise FileNotFoundError("rglob")

    monkeypatch.setattr(get_storage_service(), "delete_prefix", boom)
    response = client.delete("/api/account", headers=headers)
    assert response.status_code == 502
    assert response.json()["detail"] == "A eliminação ficou a meio. Tente novamente para terminar."
    assert "unexpected" not in response.text.lower()
