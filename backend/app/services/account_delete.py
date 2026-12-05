"""Erase one account: files, database rows, then the Clerk user.

Hiding a single receipt only sets deleted_at and keeps the file. This path
removes the account. Demo sign-in has no Clerk user, so that call is skipped.
"""

from __future__ import annotations

import logging
from urllib.parse import quote

import httpx
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.audit_log import AuditLog
from app.models.document import Document
from app.models.efatura import EfaturaLink, EfaturaSubject
from app.models.user import User
from app.models.vat_sales import VatSalesEntry
from app.services.storage import get_storage_service, user_storage_prefix

logger = logging.getLogger(__name__)


class AccountEraseError(Exception):
    """files_failed: nothing was removed. clerk_failed: data is already gone."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def delete_clerk_user(clerk_id: str) -> None:
    """DELETE the Clerk user. 404 means it is already gone."""
    secret = (get_settings().clerk_secret_key or "").strip()
    if not secret:
        raise AccountEraseError("clerk_unconfigured")
    url = f"https://api.clerk.com/v1/users/{quote(clerk_id, safe='')}"
    try:
        response = httpx.delete(
            url,
            headers={"Authorization": f"Bearer {secret}"},
            timeout=20.0,
        )
    except httpx.HTTPError:
        logger.error("Clerk user delete request failed")
        raise AccountEraseError("clerk_failed") from None
    if response.status_code in (200, 202, 204, 404):
        return
    logger.error("Clerk user delete failed with status %s", response.status_code)
    raise AccountEraseError("clerk_failed")


def erase_account(db: Session, user: User, *, delete_clerk: bool) -> None:
    """Remove the account. Files first, then rows, then Clerk.

    A file-delete failure leaves the database and the Clerk user in place.
    A Clerk failure happens after the rows are committed.
    """
    clerk_id = user.clerk_id
    prefix = user_storage_prefix(clerk_id)
    if delete_clerk and not (get_settings().clerk_secret_key or "").strip():
        raise AccountEraseError("clerk_unconfigured")

    storage = get_storage_service()
    recorded: list[str] = []
    for (storage_key,) in db.query(Document.storage_key).filter(Document.user_id == user.id):
        if not storage_key:
            continue
        if storage_key.startswith(prefix) and ".." not in storage_key.split("/"):
            recorded.append(storage_key)
        else:
            logger.warning("account erase skipped a storage key outside the user prefix")
    failed = list(storage.delete_prefix(prefix))
    for key in recorded:
        if not storage.file_exists(key):
            continue
        if not storage.delete_file(key) and storage.file_exists(key):
            failed.append(key)
    if failed:
        raise AccountEraseError("files_failed")

    user_id = user.id
    db.query(AuditLog).filter(AuditLog.user_id == user_id).delete(synchronize_session=False)
    db.query(EfaturaLink).filter(EfaturaLink.user_id == user_id).delete(synchronize_session=False)
    db.query(EfaturaSubject).filter(EfaturaSubject.user_id == user_id).delete(synchronize_session=False)
    db.query(VatSalesEntry).filter(VatSalesEntry.user_id == user_id).delete(synchronize_session=False)
    db.query(Document).filter(Document.user_id == user_id).delete(synchronize_session=False)
    db.delete(user)
    db.commit()

    if delete_clerk:
        delete_clerk_user(clerk_id)
