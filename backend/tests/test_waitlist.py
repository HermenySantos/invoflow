"""POST /api/waitlist stores one normalised email and does not keep the client address."""

from datetime import datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core import rate_limit
from app.models.waitlist import WaitlistSignup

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
