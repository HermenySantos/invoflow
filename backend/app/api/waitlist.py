"""Public waitlist. Duplicate emails and the honeypot answer the same success body.

A newly stored signup sends one confirmation when Resend is configured. A duplicate,
a honeypot, or a mail failure keeps the same public success body.
"""

import json
import uuid
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import Response
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import background_sessions, get_db
from app.core.rate_limit import RATE_LIMITS, limiter
from app.models.waitlist import WaitlistSignup
from app.services.waitlist import email_ok, honeypot_filled, normalize_email, optional_text
from app.services.waitlist_mail import deliver_waitlist_confirmation

router = APIRouter()

MAX_BODY = 8192
OK_BODY = b'{"ok":true}'
FAIL_BODY = b'{"ok":false}'


def _reply(status_code: int) -> Response:
    return Response(
        content=OK_BODY if status_code == 200 else FAIL_BODY,
        status_code=status_code,
        media_type="application/json",
        headers={"Cache-Control": "no-store"},
    )


def _json_request(request: Request) -> bool:
    media = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    return media == "application/json"


def _consent(value) -> bool:
    return value is True or value == "on"


@router.post("/waitlist")
@limiter.limit(RATE_LIMITS["waitlist"])
async def create_waitlist_signup(
    request: Request,
    background_tasks: BackgroundTasks,
    # function scope releases this connection before the response, and before
    # the confirmation task. The task opens its own session.
    db: Session = Depends(get_db, scope="function"),
):
    """Store one email. The limiter keys by client address in memory and writes nothing about it."""
    if not _json_request(request):
        return _reply(400)
    raw_body = await request.body()
    if len(raw_body) > MAX_BODY:
        return _reply(413)
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return _reply(400)
    if not isinstance(payload, dict):
        return _reply(400)

    if honeypot_filled(payload.get("extra")):
        return _reply(200)

    email = normalize_email(payload.get("email"))
    if not (email_ok(email) and _consent(payload.get("consent"))):
        return _reply(400)

    # Fixed before commit. Reading the id afterwards would start another
    # transaction on this request session.
    signup_id = str(uuid.uuid4())
    row = WaitlistSignup(
        id=signup_id,
        email=email,
        consent=True,
        utm_source=optional_text(payload.get("utm_source")),
        utm_medium=optional_text(payload.get("utm_medium")),
        utm_campaign=optional_text(payload.get("utm_campaign")),
        received_at=datetime.utcnow(),
    )
    try:
        db.add(row)
        db.commit()
    except IntegrityError:
        db.rollback()
        return _reply(200)

    background_tasks.add_task(
        deliver_waitlist_confirmation,
        background_sessions(request),
        signup_id,
        payload.get("lang"),
    )
    return _reply(200)
