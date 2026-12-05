"""Erase one account: database rows, then files, then the Clerk user.

Hiding a single receipt only sets deleted_at and keeps the file. This path
removes the account. Demo sign-in has no Clerk user, so that call is skipped.

Rows and the deleted-account marker commit together. Storage is deleted after
that commit. A retry finds the marker and finishes the files and the Clerk user.
"""

from __future__ import annotations

import logging
from datetime import datetime
from urllib.parse import quote

import httpx
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.audit_log import AuditLog
from app.models.deleted_account import DeletedAccount
from app.models.document import Document
from app.models.efatura import EfaturaLink, EfaturaSubject
from app.models.user import User
from app.models.vat_sales import VatSalesEntry
from app.services.storage import get_storage_service, user_storage_prefix

logger = logging.getLogger(__name__)


class AccountEraseError(Exception):
    """files_failed: the erase stopped after the rows. clerk_failed: only the login remains."""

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


def account_was_deleted(db: Session, clerk_id: str) -> bool:
    return (
        db.query(DeletedAccount).filter(DeletedAccount.clerk_id == clerk_id).first() is not None
    )


def _drop_rows(db: Session, user: User) -> None:
    clerk_id = user.clerk_id
    user_id = user.id
    if not account_was_deleted(db, clerk_id):
        db.add(DeletedAccount(clerk_id=clerk_id, deleted_at=datetime.utcnow()))
    db.query(AuditLog).filter(AuditLog.user_id == user_id).delete(synchronize_session=False)
    db.query(EfaturaLink).filter(EfaturaLink.user_id == user_id).delete(synchronize_session=False)
    db.query(EfaturaSubject).filter(EfaturaSubject.user_id == user_id).delete(synchronize_session=False)
    db.query(VatSalesEntry).filter(VatSalesEntry.user_id == user_id).delete(synchronize_session=False)
    db.query(Document).filter(Document.user_id == user_id).delete(synchronize_session=False)
    db.delete(user)


def _finish_files_and_clerk(clerk_id: str, *, delete_clerk: bool) -> None:
    prefix = user_storage_prefix(clerk_id)
    storage = get_storage_service()
    try:
        storage.delete_prefix(prefix)
    except Exception:
        logger.error("account erase could not list or delete storage")
    try:
        still_there = [key for key in storage.list_prefix(prefix) if storage.file_exists(key)]
    except Exception:
        raise AccountEraseError("files_failed") from None
    if still_there:
        raise AccountEraseError("files_failed")
    if delete_clerk:
        delete_clerk_user(clerk_id)


def erase_account(db: Session, user: User, *, delete_clerk: bool) -> None:
    """Remove the account. Rows first, then storage, then Clerk.

    The deleted-account marker and the rows commit in one transaction. Storage
    runs after that. A failure there leaves the rows gone and the files
    unfinished; the next delete finishes them. It does not mean the account
    was left unchanged.
    """
    clerk_id = user.clerk_id
    if delete_clerk and not (get_settings().clerk_secret_key or "").strip():
        raise AccountEraseError("clerk_unconfigured")
    # Keys outside the user prefix are not deleted. The rows still go.
    prefix = user_storage_prefix(clerk_id)
    for (storage_key,) in db.query(Document.storage_key).filter(Document.user_id == user.id):
        if storage_key and not (
            storage_key.startswith(prefix) and ".." not in storage_key.split("/")
        ):
            logger.warning("account erase skipped a storage key outside the user prefix")

    try:
        _drop_rows(db, user)
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        if not account_was_deleted(db, clerk_id):
            raise
    _finish_files_and_clerk(clerk_id, delete_clerk=delete_clerk)


def resume_account_erase(db: Session, clerk_id: str, *, delete_clerk: bool) -> None:
    """Finish an erase whose rows are already gone."""
    if not account_was_deleted(db, clerk_id):
        return
    if delete_clerk and not (get_settings().clerk_secret_key or "").strip():
        raise AccountEraseError("clerk_unconfigured")
    _finish_files_and_clerk(clerk_id, delete_clerk=delete_clerk)
