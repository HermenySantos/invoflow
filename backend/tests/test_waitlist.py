"""POST /api/waitlist stores one normalised email and does not keep the client address."""

import asyncio
import logging
import time
from datetime import datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core import rate_limit
from app.core.config import get_settings
from app.models.waitlist import WaitlistSignup
from app.services import waitlist_mail

OK = b'{"ok":true}'


def post(client: TestClient, email="ana@example.com", **fields):
    body = {
        "email": email,
        "consent": True,
        "extra": "",
        "utm_source": "",
        "utm_medium": "",
        "utm_campaign": "",
    }
    body.update(fields)
    return client.post("/api/waitlist", json=body)


def rows(db: Session) -> list[WaitlistSignup]:
    db.expire_all()
    return db.query(WaitlistSignup).all()


def test_signup_is_stored_normalised(client: TestClient, db: Session):
    response = post(
        client,
        "  Ana@Example.COM. ",
        utm_source="  newsletter  ",
        utm_medium="email",
        utm_campaign="launch",
    )

    assert response.status_code == 200
    assert response.content == OK
    assert response.headers["cache-control"] == "no-store"
    stored = rows(db)
    assert len(stored) == 1
    row = stored[0]
    assert row.email == "ana@example.com"
    assert row.consent is True
    assert row.utm_source == "newsletter"
    assert row.utm_medium == "email"
    assert row.utm_campaign == "launch"
    assert row.received_at > datetime.utcnow() - timedelta(minutes=5)
    assert "ip" not in WaitlistSignup.__table__.columns


def test_duplicate_email_returns_the_same_body_and_does_not_insert(client: TestClient, db: Session):
    assert post(client, "Ana@Example.com").content == OK
    again = post(client, "\uff21na@example.com")

    assert again.status_code == 200
    assert again.content == OK
    stored = rows(db)
    assert len(stored) == 1
    assert stored[0].email == "ana@example.com"


def test_international_domain_is_stored_as_the_url_host(client: TestClient, db: Session):
    assert post(client, "Ana@Exämple.com").status_code == 200
    assert rows(db)[0].email == "ana@xn--exmple-cua.com"


def test_consent_on_is_accepted_and_empty_utm_is_left_empty(client: TestClient, db: Session):
    assert post(client, consent="on").status_code == 200
    row = rows(db)[0]
    assert row.consent is True
    assert row.utm_source is None
    assert row.utm_medium is None
    assert row.utm_campaign is None


def test_honeypot_returns_success_and_stores_nothing(client: TestClient, db: Session):
    response = post(client, "bot@example.com", extra="company")

    assert response.status_code == 200
    assert response.content == OK
    assert rows(db) == []


def test_whitespace_honeypot_is_not_a_honeypot(client: TestClient, db: Session):
    assert post(client, "not-an-email", extra="   ").status_code == 400
    assert rows(db) == []


def test_invalid_signups_are_not_stored(client: TestClient, db: Session, monkeypatch):
    monkeypatch.setattr(rate_limit.settings, "rate_limit_waitlist", "30/hour")
    headers = {"content-type": "application/json"}

    assert post(client, "not-an-email").status_code == 400
    assert post(client, "a@b.co", consent=False).status_code == 400
    assert post(client, "a@b.co", consent="yes").status_code == 400
    assert client.post("/api/waitlist", json={"email": "a@b.co"}).status_code == 400
    assert client.post("/api/waitlist", content=b"[]", headers=headers).status_code == 400
    assert client.post("/api/waitlist", content=b"{", headers=headers).status_code == 400
    assert client.post("/api/waitlist", data={"email": "a@b.co", "consent": "on"}).status_code == 400
    assert client.post("/api/waitlist", content=b"x" * 8193, headers=headers).status_code == 413
    assert rows(db) == []


def test_email_of_200_characters_is_stored_and_201_is_refused(client: TestClient, db: Session):
    accepted = ("a" * 188) + "@example.com"
    refused = ("a" * 189) + "@example.com"
    assert len(accepted) == 200
    assert len(refused) == 201

    stored = post(client, accepted)
    assert stored.status_code == 200
    assert rows(db)[0].email == accepted

    rejected = post(client, refused)
    assert rejected.status_code == 400
    assert [row.email for row in rows(db)] == [accepted]


def test_rate_limit_stops_a_further_signup(client: TestClient, db: Session, monkeypatch):
    monkeypatch.setattr(rate_limit.settings, "rate_limit_waitlist", "2/hour")

    assert post(client, "a@example.com").status_code == 200
    assert post(client, "b@example.com").status_code == 200
    blocked = post(client, "c@example.com")

    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1
    assert {row.email for row in rows(db)} == {"a@example.com", "b@example.com"}


def test_honeypot_requests_count_toward_the_rate_limit(client: TestClient, db: Session, monkeypatch):
    monkeypatch.setattr(rate_limit.settings, "rate_limit_waitlist", "2/hour")

    assert post(client, "bot@example.com", extra="x").status_code == 200
    assert post(client, "bot@example.com", extra="y").status_code == 200
    blocked = post(client, "real@example.com")

    assert blocked.status_code == 429
    assert rows(db) == []


PT_TEXT = (
    "Obrigado. O seu email está na lista da Invoflow.\n"
    "\n"
    "Se este pedido não foi seu, responda a esta mensagem para retirarmos o seu email da lista.\n"
    "\n"
    "Invoflow\n"
    "contacto@invoflow.pt\n"
)
EN_TEXT = (
    "Thanks. Your email is on the Invoflow list.\n"
    "\n"
    "If this request wasn't yours, reply to this message and we will remove your email from the list.\n"
    "\n"
    "Invoflow\n"
    "contacto@invoflow.pt\n"
)


@pytest.fixture
def resend(monkeypatch):
    """Record Resend calls. The key is a test value, not a credential."""
    posts = []

    class Response:
        def __init__(self, status_code: int):
            self.status_code = status_code

    class Client:
        status_code = 200
        error = None
        before_post = None

        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, headers=None, json=None):
            if Client.before_post is not None:
                Client.before_post()
            posts.append({"url": url, "headers": headers, "json": json})
            if Client.error is not None:
                raise Client.error
            return Response(Client.status_code)

    monkeypatch.setattr(waitlist_mail.httpx, "AsyncClient", Client)
    monkeypatch.setattr(get_settings(), "resend_api_key", "test-resend-key")
    Client.posts = posts
    return Client


def _mail_log(caplog) -> str:
    return "\n".join(
        record.getMessage()
        for record in caplog.records
        if record.name == "app.services.waitlist_mail"
    )


def test_confirmation_language_follows_the_landing():
    portuguese = waitlist_mail.confirmation_for(None)
    english = waitlist_mail.confirmation_for(" en ")

    assert portuguese.subject == "Está na lista da Invoflow"
    assert portuguese.text == PT_TEXT
    assert 'lang="pt-PT"' in portuguese.html
    assert "O seu email está na lista da Invoflow." in portuguese.html
    assert english.subject == "You're on the Invoflow list"
    assert english.text == EN_TEXT
    assert 'lang="en"' in english.html
    assert waitlist_mail.confirmation_for("pt").subject == portuguese.subject
    assert waitlist_mail.confirmation_for("de").subject == portuguese.subject
    assert waitlist_mail.confirmation_for("EN").subject == english.subject


def test_new_signup_sends_one_confirmation(client: TestClient, db: Session, resend):
    response = post(client, "  Ana@Example.COM ")

    assert response.status_code == 200
    assert response.content == OK
    assert response.headers["cache-control"] == "no-store"
    stored = rows(db)
    assert len(stored) == 1
    assert len(resend.posts) == 1
    sent = resend.posts[0]
    assert sent["url"] == "https://api.resend.com/emails"
    assert sent["headers"]["Authorization"] == "Bearer test-resend-key"
    assert sent["headers"]["Idempotency-Key"] == stored[0].id
    body = sent["json"]
    assert body["from"] == "Invoflow <contacto@invoflow.pt>"
    assert body["reply_to"] == ["contacto@invoflow.pt"]
    assert body["to"] == ["ana@example.com"]
    assert body["subject"] == "Está na lista da Invoflow"
    assert body["text"] == PT_TEXT
    assert "O seu email está na lista da Invoflow." in body["html"]
    assert 'lang="pt-PT"' in body["html"]


def test_english_signup_sends_the_english_confirmation(client: TestClient, db: Session, resend):
    assert post(client, "ada@example.com", lang="en").status_code == 200

    assert len(resend.posts) == 1
    body = resend.posts[0]["json"]
    assert body["to"] == ["ada@example.com"]
    assert body["subject"] == "You're on the Invoflow list"
    assert body["text"] == EN_TEXT
    assert 'lang="en"' in body["html"]


def test_duplicate_signup_does_not_send_again(client: TestClient, db: Session, resend):
    assert post(client, "Ana@Example.com").content == OK
    again = post(client, "\uff21na@example.com")

    assert again.status_code == 200
    assert again.content == OK
    assert len(rows(db)) == 1
    assert len(resend.posts) == 1
    assert resend.posts[0]["json"]["to"] == ["ana@example.com"]


def test_honeypot_does_not_send(client: TestClient, db: Session, resend):
    response = post(client, "bot@example.com", extra="company")

    assert response.status_code == 200
    assert response.content == OK
    assert rows(db) == []
    assert resend.posts == []


def test_invalid_signup_does_not_send(client: TestClient, db: Session, resend):
    assert post(client, "not-an-email").status_code == 400
    assert rows(db) == []
    assert resend.posts == []


def test_missing_resend_key_still_stores_the_signup(client: TestClient, db: Session, monkeypatch):
    opened = []

    class Client:
        def __init__(self, *args, **kwargs):
            opened.append("open")

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, *args, **kwargs):
            opened.append("post")
            raise AssertionError("mail was called without a key")

    monkeypatch.setattr(waitlist_mail.httpx, "AsyncClient", Client)
    monkeypatch.setattr(get_settings(), "resend_api_key", "   ")

    response = post(client, "Ana@Example.com")

    assert response.status_code == 200
    assert response.content == OK
    assert rows(db)[0].email == "ana@example.com"
    assert opened == []


def test_resend_http_error_does_not_break_signup(client: TestClient, db: Session, resend, caplog):
    resend.status_code = 503
    with caplog.at_level(logging.WARNING, logger="app.services.waitlist_mail"):
        response = post(client, "Ana@Example.com")
        resend.status_code = 200
        again = post(client, "ana@example.com")

    assert response.status_code == 200
    assert response.content == OK
    assert again.status_code == 200
    assert again.content == OK
    assert len(rows(db)) == 1
    assert len(resend.posts) == 1
    logged = _mail_log(caplog)
    assert "HTTP 503" in logged
    assert "ana@example.com" not in logged
    assert "Ana@Example.com" not in logged
    assert "test-resend-key" not in logged


def test_confirmation_runs_after_the_response_without_the_request_session(
    client: TestClient, db: Session, resend
):
    """The Resend call sees the request session already closed, and its own session too."""
    from app.core.database import get_db as real_get_db
    from app.main import app
    from tests.conftest import TestingSessionLocal, override_get_db

    opened = []

    def tracking_get_db():
        session = TestingSessionLocal()
        record = {"session": session, "open": True}
        opened.append(record)
        try:
            yield session
        finally:
            record["open"] = False
            session.close()

    def before_post():
        opened_now.append([record["open"] for record in opened])
        opened_now.append([record["session"].in_transaction() for record in opened])

    opened_now = []
    app.dependency_overrides[real_get_db] = tracking_get_db
    resend.before_post = before_post
    try:
        response = post(client, "Ana@Example.com")
    finally:
        app.dependency_overrides[real_get_db] = override_get_db

    assert response.status_code == 200
    assert response.content == OK
    assert rows(db)[0].email == "ana@example.com"
    assert len(resend.posts) == 1
    # First session is the request. The next is the confirmation's own session.
    assert len(opened) == 2
    assert opened_now[0] == [False, False]
    assert opened_now[1] == [False, False]


def test_resend_deadline_bounds_the_whole_call(client: TestClient, db: Session, resend, monkeypatch, caplog):
    async def hang(self, url, headers=None, json=None):
        await asyncio.sleep(1)

    monkeypatch.setattr(waitlist_mail, "DEADLINE_SECONDS", 0.05)
    monkeypatch.setattr(resend, "post", hang)
    started = time.monotonic()
    with caplog.at_level(logging.WARNING, logger="app.services.waitlist_mail"):
        response = post(client, "Ana@Example.com")
    elapsed = time.monotonic() - started

    assert response.status_code == 200
    assert response.content == OK
    assert rows(db)[0].email == "ana@example.com"
    assert elapsed < 0.5
    logged = _mail_log(caplog)
    assert "TimeoutError" in logged
    assert "ana@example.com" not in logged
    assert "test-resend-key" not in logged


def test_resend_transport_error_does_not_break_signup(client: TestClient, db: Session, resend, caplog):
    resend.error = httpx.ConnectError("connection refused")
    with caplog.at_level(logging.WARNING, logger="app.services.waitlist_mail"):
        response = post(client, "Ana@Example.com")

    assert response.status_code == 200
    assert response.content == OK
    assert rows(db)[0].email == "ana@example.com"
    assert len(resend.posts) == 1
    logged = _mail_log(caplog)
    assert "ConnectError" in logged
    assert "connection refused" not in logged
    assert "ana@example.com" not in logged
    assert "test-resend-key" not in logged
