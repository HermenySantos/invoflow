"""e-Fatura pull.

Public surface: InvoiceQuery, EFaturaInvoice, EFaturaClient, build_efatura_client,
import_purchases. Adapters return domain invoices. The importer writes new
purchases and link rows.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
import uuid
from dataclasses import asdict, dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Callable, Literal, Optional, Protocol, Sequence

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

from app.core.db_errors import is_interrupted, sqlstate
from app.models.audit_log import AuditLog
from app.models.document import Document
from app.models.efatura import EfaturaLink, EfaturaSubject
from app.models.user import User
from app.schemas.document import fold_series_text, parse_document_number
from app.services.audit import drop_accepted_series_mismatch, log_auto_categorize, log_event
from app.services.categorization import categorize_document

DocumentType = Literal["FT", "FS", "FR", "NC", "ND", "PF", "OR", "RG", "GT"]
FiscalStatus = Literal["normal", "cancelled", "invoiced"]
PartyRole = Literal["acquirer", "issuer", "not_party"]

_DOCUMENT_TYPES = ("FT", "FS", "FR", "NC", "ND", "PF", "OR", "RG", "GT")
_FISCAL_STATUSES = ("normal", "cancelled", "invoiced")
_STORABLE_TYPES = ("FT", "FS", "FR", "ND")
_REVIEW_TYPES = ("PF", "OR", "RG", "GT")
_CONCRETE_AT_TYPES = frozenset({"FT", "FS", "FR", "NC", "ND"})
_STORABLE_FISCAL = ("normal", "invoiced")
_NIF = re.compile(r"^\d{9}$")
_CENT = Decimal("0.01")
_GROSS_TOLERANCE = Decimal("0.50")
_LINKED_WARNING = "Linked to an existing receipt without copying e-Fatura figures."
_HIDDEN_WARNING = "Linked to a hidden receipt without restoring it or copying e-Fatura figures."
_CANCELLED_WARNING = "e-Fatura fiscal status changed to cancelled. The receipt was not changed."


@dataclass(frozen=True)
class VatLine:
    tax_type: str
    region: str
    tax_code: str
    percentage: Optional[Decimal]
    taxable: Decimal
    tax: Decimal
    exemption_code: Optional[str]


@dataclass(frozen=True)
class EFaturaInvoice:
    """Parsed consultation row. issuer_nif is the supplier. acquirer_nif is the buyer."""

    document_type: DocumentType
    invoice_number: str
    issue_date: date
    issuer_nif: str
    acquirer_nif: Optional[str]
    acquirer_country: Optional[str]
    fiscal_status: FiscalStatus
    lines: tuple[VatLine, ...]
    tax_payable: Optional[Decimal]
    net_total: Optional[Decimal]
    gross_total: Optional[Decimal]
    atcud: Optional[str] = None
    issuer_name: Optional[str] = None


@dataclass(frozen=True)
class InvoiceQuery:
    taxpayer_nif: str
    period_start: date
    period_end: date


class EFaturaClient(Protocol):
    def fetch(self, query: InvoiceQuery) -> tuple[EFaturaInvoice, ...]:
        """Return domain invoices."""


class EFaturaDisabled(Exception):
    """Flag is off. The fixture file has not been opened."""


class EFaturaConfigError(Exception):
    """Endpoint is set but a sandbox credential is empty. No socket was opened."""


class EFaturaSubjectMismatch(Exception):
    """This user already has a different taxpayer NIF stored."""


@dataclass(frozen=True)
class Skipped:
    source_key: str
    outcome: str
    warning: Optional[str] = None


@dataclass(frozen=True)
class ImportResult:
    created: tuple[str, ...]
    linked_existing: tuple[str, ...]
    unchanged: tuple[str, ...]
    skipped: tuple[Skipped, ...]
    warnings: tuple[str, ...]


def _taxpayer_of_username(username: str) -> Optional[str]:
    """The NIF a sandbox sub-user belongs to, from ``NIF`` or ``NIF/subuser``."""
    head = username.strip().split("/", 1)[0]
    if _NIF.fullmatch(head):
        return head
    return None


def _credential_pair(nif: str, username: str, password: str) -> tuple[str, str]:
    username = username.strip()
    if not username or not password:
        raise EFaturaConfigError(
            f"Sandbox credential for taxpayer {nif} needs a username and a password"
        )
    if _taxpayer_of_username(username) != nif:
        raise EFaturaConfigError(
            f"Sandbox username for taxpayer {nif} must be that taxpayer's sub-user"
        )
    return username, password


def sandbox_credentials(settings: object) -> dict[str, tuple[str, str]]:
    """Username and password per taxpayer NIF. Empty when nothing is configured.

    ``EFATURA_SANDBOX_SECRETS`` is a JSON object keyed by NIF. The legacy
    ``EFATURA_USERNAME`` / ``EFATURA_PASSWORD`` pair applies only to the NIF in
    that username, and only when the map has no entry for it. A password is
    never used for a different taxpayer. Nothing here is written to a table.
    """
    raw = str(getattr(settings, "efatura_sandbox_secrets", "") or "").strip()
    secrets: dict[str, tuple[str, str]] = {}
    if raw:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise EFaturaConfigError("EFATURA_SANDBOX_SECRETS is not valid JSON") from exc
        if not isinstance(data, dict):
            raise EFaturaConfigError(
                "EFATURA_SANDBOX_SECRETS must be an object keyed by taxpayer NIF"
            )
        for nif, cred in data.items():
            if not isinstance(nif, str) or not _NIF.fullmatch(nif):
                raise EFaturaConfigError(
                    "EFATURA_SANDBOX_SECRETS keys must be 9-digit taxpayer NIFs"
                )
            if not isinstance(cred, dict):
                raise EFaturaConfigError(
                    f"Sandbox credential for taxpayer {nif} must be an object"
                )
            password = cred.get("password")
            secrets[nif] = _credential_pair(
                nif,
                str(cred.get("username") or ""),
                password if isinstance(password, str) else "",
            )
    username = str(getattr(settings, "efatura_username", "") or "")
    password = str(getattr(settings, "efatura_password", "") or "")
    legacy = _taxpayer_of_username(username)
    if legacy and password and legacy not in secrets:
        secrets[legacy] = _credential_pair(legacy, username, password)
    return secrets


def build_efatura_client(settings: object) -> EFaturaClient:
    """Select the adapter. Do not call this from lifespan.

    Flag off raises EFaturaDisabled and does not open the fixture.
    An empty endpoint uses the fixture and does not read a secret.
    A set endpoint with no per-taxpayer credential, or a blank AT public key,
    raises EFaturaConfigError. Otherwise the SOAP adapter is returned and its
    fetch does not connect.
    """
    enabled = bool(getattr(settings, "efatura_pull_enabled", False))
    if not enabled:
        raise EFaturaDisabled("e-Fatura pull is disabled")

    endpoint = str(getattr(settings, "efatura_endpoint", "") or "").strip()
    if not endpoint:
        return FixtureEFaturaClient()

    secrets = sandbox_credentials(settings)
    at_public_key = str(getattr(settings, "efatura_at_public_key_pem", "") or "").strip()
    if not secrets or not at_public_key:
        raise EFaturaConfigError(
            "EFATURA_ENDPOINT is set but EFATURA_USERNAME, EFATURA_PASSWORD, "
            "EFATURA_SANDBOX_SECRETS, or EFATURA_AT_PUBLIC_KEY_PEM is empty"
        )
    return SoapEFaturaClient(
        endpoint=endpoint,
        secrets=secrets,
        at_public_key_pem=at_public_key,
        client_cert_pem=str(getattr(settings, "efatura_client_cert_pem", "") or ""),
        client_key_pem=str(getattr(settings, "efatura_client_key_pem", "") or ""),
    )


def _fixture_path() -> Path:
    return Path(__file__).resolve().parent / "efatura_fixtures" / "purchases.json"


def _load_fixture_rows() -> list[dict]:
    payload = json.loads(_fixture_path().read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("e-Fatura fixture must be a list")
    return payload


class FixtureEFaturaClient:
    def fetch(self, query: InvoiceQuery) -> tuple[EFaturaInvoice, ...]:
        """Read the fixture here. Keep rows whose issue date is inside the query."""
        invoices = []
        for row in _load_fixture_rows():
            invoice = _parse_invoice(row)
            if query.period_start <= invoice.issue_date <= query.period_end:
                invoices.append(invoice)
        return tuple(invoices)


class SoapEFaturaClient:
    """Selected when sandbox settings are present. fetch does not connect.

    The password for one taxpayer is not kept as the client's only password.
    ``fetch`` reads the credential for ``query.taxpayer_nif`` and no other.
    """

    def __init__(
        self,
        *,
        endpoint: str,
        at_public_key_pem: str,
        secrets: Optional[dict[str, tuple[str, str]]] = None,
        username: str = "",
        password: str = "",
        client_cert_pem: str = "",
        client_key_pem: str = "",
    ) -> None:
        self._endpoint = endpoint
        self._at_public_key_pem = at_public_key_pem
        self._client_cert_pem = client_cert_pem
        self._client_key_pem = client_key_pem
        checked: dict[str, tuple[str, str]] = {}
        for nif, cred in (secrets or {}).items():
            if not isinstance(cred, tuple) or len(cred) != 2:
                raise EFaturaConfigError(
                    f"Sandbox credential for taxpayer {nif} must be a username and a password"
                )
            checked[nif] = _credential_pair(nif, cred[0], cred[1])
        legacy = _taxpayer_of_username(username)
        if legacy and password and legacy not in checked:
            checked[legacy] = _credential_pair(legacy, username, password)
        self._secrets = checked

    def username_for(self, taxpayer_nif: str) -> str:
        """The sub-user for this taxpayer only. Raises when that NIF has no secret."""
        cred = self._secrets.get(taxpayer_nif)
        if cred is None:
            raise EFaturaConfigError(
                "No sandbox credential for this taxpayer. "
                "Set EFATURA_SANDBOX_SECRETS keyed by that NIF."
            )
        return cred[0]

    def fetch(self, query: InvoiceQuery) -> tuple[EFaturaInvoice, ...]:
        nif = getattr(query, "taxpayer_nif", None)
        if not isinstance(nif, str):
            raise EFaturaConfigError(
                "No sandbox credential for this taxpayer. "
                "Set EFATURA_SANDBOX_SECRETS keyed by that NIF."
            )
        # Select this taxpayer's sub-user before any socket. GIL-137 still does not connect.
        self.username_for(nif)
        raise NotImplementedError("e-Fatura test-environment consultation is not implemented")


def import_purchases(
    db: Session,
    *,
    user_id: str,
    taxpayer_nif: str,
    invoices: Sequence[EFaturaInvoice],
    after_invoice: Optional[Callable[[EFaturaInvoice], None]] = None,
) -> ImportResult:
    """Store acquirer purchases on Document and record every row on a link.

    The caller commits. This function does not. Each invoice runs in a savepoint,
    so a failed invoice does not undo the caller's uncommitted work or the other
    invoices. ``after_invoice`` is a test hook, called inside the savepoint.
    """
    if not _NIF.fullmatch(taxpayer_nif or ""):
        raise ValueError("taxpayer_nif must be 9 digits")

    # The edits read below must hold until commit, so no identity edit may land mid-pull.
    lock_account(db, user_id, wait_seconds=PULL_LOCK_WAIT_SECONDS)
    subject = db.query(EfaturaSubject).filter(EfaturaSubject.user_id == user_id).one_or_none()
    if subject is None:
        subject = EfaturaSubject(
            user_id=user_id,
            taxpayer_nif=taxpayer_nif,
            updated_at=datetime.utcnow(),
        )
        db.add(subject)
        db.flush()
    elif subject.taxpayer_nif != taxpayer_nif:
        raise EFaturaSubjectMismatch(
            "taxpayer NIF does not match the one stored for this account"
        )

    created: list[str] = []
    linked_existing: list[str] = []
    unchanged: list[str] = []
    skipped: list[Skipped] = []
    warnings: list[str] = []

    edits = _user_edits(db, user_id)
    _align_edited_at_rows(db, user_id, edits)
    known = _known_at_invoices(db, user_id, invoices, edits)
    for invoice in invoices:
        outcome = None
        key = _source_key(invoice)
        for attempt in range(2):
            try:
                with db.begin_nested():
                    outcome = _import_one(
                        db,
                        user_id=user_id,
                        taxpayer_nif=taxpayer_nif,
                        invoice=invoice,
                        known=known,
                        edits=edits,
                    )
                    db.flush()
                    if after_invoice is not None:
                        after_invoice(invoice)
                break
            except OperationalError as exc:
                if not is_pg_deadlock(exc):
                    raise
                logger.warning("e-Fatura import deadlock on %s; retrying", key)
                if attempt == 0:
                    continue
                logger.warning("e-Fatura import deadlock on %s; recorded as failed", key)
                warning = "A importação deste documento falhou após duas tentativas."
                skipped.append(Skipped(key, "deadlock", warning))
                warnings.append(f"{key}: {warning}")
                outcome = None
                break
            except IntegrityError:
                link = (
                    db.query(EfaturaLink)
                    .filter(
                        EfaturaLink.user_id == user_id,
                        EfaturaLink.source_key == key,
                    )
                    .one_or_none()
                )
                unchanged.append(key if link is None else link.source_key)
                outcome = None
                break
        if outcome is None:
            continue

        if outcome.kind == "created" and outcome.document_id:
            created.append(outcome.document_id)
        elif outcome.kind == "linked" and outcome.document_id:
            linked_existing.append(outcome.document_id)
        elif outcome.kind == "unchanged":
            unchanged.append(outcome.source_key)
        elif outcome.kind == "skipped":
            skipped.append(Skipped(outcome.source_key, outcome.outcome, outcome.warning))
        if outcome.warning and outcome.kind in ("linked", "skipped", "unchanged", "created"):
            warnings.append(outcome.warning)

    return ImportResult(
        created=tuple(created),
        linked_existing=tuple(linked_existing),
        unchanged=tuple(unchanged),
        skipped=tuple(skipped),
        warnings=tuple(warnings),
    )


EDIT_LOCK_WAIT_SECONDS = 10
PULL_LOCK_WAIT_SECONDS = 30
LOCK_HOLDER_IDLE_SECONDS = 30
LOCK_HOLDER_STATEMENT_SECONDS = 60
MAX_LOCK_WAITERS = 3
# application_name is capped at 63 bytes: prefix, 36-byte id, role, epoch ms.
_LOCK_TAG = "ifl:"


class AccountBusy(Exception):
    """The account lock was not free within the wait. The transaction is aborted."""


class CopyRefused(Exception):
    """The user asked to copy AT figures and this link cannot.

    reason is no_document, hidden, or no_totals. Nothing was written.
    """

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


def lock_account(db: Session, user_id: str, *, wait_seconds: int) -> None:
    """Serialise a pull with the account's edits that change how its rows match.

    A pull reads the account's user edits once, at its start. A PATCH that
    renumbers a row must not commit between that read and the pull's commit.
    Both take this lock first, before any document or link lock.

    The lock is FOR NO KEY UPDATE, so inserting a receipt, a VAT-on-sales
    entry or an AT row for the account (a foreign-key check) never waits on it.

    On Postgres the wait is bounded, and so is the holder: a holder that goes
    idle or runs one statement past its limit is ended by the server, which
    frees the lock. Waiters share one budget, counted from the earliest of the
    current holder's start and the oldest waiter's start, in every worker, so
    a retry does not wait the whole budget again. Past MAX_LOCK_WAITERS, or
    once the budget is spent, a waiter only tries the lock once. The count and
    the waiter tag are published under one advisory lock, so simultaneous
    arrivals cannot all pass the cap before any tag is visible. That advisory
    lock is released before this session waits on the account row. Raises
    AccountBusy when the lock is not free in time.
    """
    query = db.query(User.id).filter(User.id == user_id)
    if db.get_bind().dialect.name != "postgresql":
        query.with_for_update(key_share=True).one_or_none()
        return
    remaining_ms = _admit_waiter(db, user_id, wait_seconds)
    try:
        if remaining_ms <= 0:
            query.with_for_update(key_share=True, nowait=True).one_or_none()
        else:
            # lock_timeout restarts for each lock in the queue (the tuple, then
            # the holder), so only statement_timeout bounds the whole wait.
            db.execute(text(f"SET LOCAL lock_timeout = '{int(remaining_ms)}ms'"))
            db.execute(text(f"SET LOCAL statement_timeout = '{int(remaining_ms)}ms'"))
            query.with_for_update(key_share=True).one_or_none()
    except OperationalError as exc:
        if _sqlstate(exc) in {"55P03", "57014"}:
            raise AccountBusy(user_id) from exc
        raise
    _tag_lock(db, user_id, "h")
    db.execute(text("SET LOCAL lock_timeout TO DEFAULT"))
    db.execute(text(f"SET LOCAL idle_in_transaction_session_timeout = '{LOCK_HOLDER_IDLE_SECONDS}s'"))
    db.execute(text(f"SET LOCAL statement_timeout = '{LOCK_HOLDER_STATEMENT_SECONDS}s'"))


def _admit_waiter(db: Session, user_id: str, wait_seconds: int) -> int:
    """What is left of the lock budget, after this session is visible as a waiter.

    The advisory lock is session-level and is released before the caller waits
    on the account row. A failure rolls the transaction back, which clears a
    waiter tag, and then releases the advisory lock so a pooled connection
    does not keep it.
    """
    params = {"key": f"{_LOCK_TAG}admit:{user_id}"}
    db.execute(text("SELECT pg_advisory_lock(hashtextextended(:key, 0))"), params)
    try:
        remaining_ms = _shared_wait_ms(db, user_id, wait_seconds)
        if remaining_ms > 0:
            _tag_lock(db, user_id, "w")
        return remaining_ms
    finally:
        _unlock_admission(db, params)


def _unlock_admission(db: Session, params: dict[str, str]) -> None:
    unlock = text("SELECT pg_advisory_unlock(hashtextextended(:key, 0))")
    try:
        db.execute(unlock, params)
    except Exception:
        db.rollback()
        db.execute(unlock, params)


def _tag_lock(db: Session, user_id: str, role: str) -> None:
    """Publish this transaction as the account's lock waiter ('w') or holder ('h').

    The tag is transaction-local, so commit or rollback clears it.
    """
    db.execute(
        text(
            "SELECT set_config('application_name', "
            ":tag || floor(extract(epoch FROM clock_timestamp()) * 1000)::bigint, true)"
        ),
        {"tag": f"{_LOCK_TAG}{user_id}:{role}:"},
    )


def _shared_wait_ms(db: Session, user_id: str, wait_seconds: int) -> int:
    """What is left of this account's lock budget for a new waiter, in ms."""
    db.execute(text("SELECT pg_stat_clear_snapshot()"))
    rows = db.execute(
        text(
            "SELECT split_part(application_name, ':', 3) AS role, "
            "split_part(application_name, ':', 4)::bigint AS since_ms, "
            "floor(extract(epoch FROM clock_timestamp()) * 1000)::bigint AS now_ms "
            "FROM pg_stat_activity "
            "WHERE application_name LIKE :prefix AND pid <> pg_backend_pid()"
        ),
        {"prefix": f"{_LOCK_TAG}{user_id}:%"},
    ).all()
    if not rows:
        return wait_seconds * 1000
    if sum(1 for row in rows if row.role == "w") >= MAX_LOCK_WAITERS:
        return 0
    started = min(row.since_ms for row in rows)
    return started + wait_seconds * 1000 - rows[0].now_ms


@dataclass
class _Outcome:
    kind: str
    source_key: str
    outcome: str = ""
    document_id: Optional[str] = None
    warning: Optional[str] = None


def _import_one(
    db: Session,
    *,
    user_id: str,
    taxpayer_nif: str,
    invoice: EFaturaInvoice,
    known: set[_KnownInvoice],
    edits: _UserEdits,
) -> _Outcome:
    source_key, existing = _resolve_source_key(db, user_id, invoice)
    if existing is not None:
        # Documents first, then this link. Delete uses the same order.
        _lock_documents_then_links(
            db,
            [existing.document_id] if existing.document_id else [],
            [existing.id],
        )
        db.refresh(existing)
    payload = _payload(invoice)
    if existing is not None and is_unplaced(existing):
        held_warning = existing.warning
        outcome = _place_invoice(
            db,
            user_id=user_id,
            taxpayer_nif=taxpayer_nif,
            invoice=invoice,
            known=known,
            edits=edits,
            source_key=source_key,
            payload=payload,
            link=existing,
        )
        if outcome.outcome == "ambiguous_duplicate" and outcome.warning == held_warning:
            return _Outcome("unchanged", source_key, outcome.outcome)
        return outcome
    if existing is not None:
        warning = None
        if existing.fiscal_status != "cancelled" and invoice.fiscal_status == "cancelled":
            warning = _CANCELLED_WARNING
            existing.warning = warning
        existing.fiscal_status = invoice.fiscal_status
        existing.payload_json = payload
        existing.updated_at = datetime.utcnow()
        _retire_printed_pair(db, existing.document_id, invoice.document_type)
        restored = restore_orphaned_link(db, existing, invoice, audit_source="efatura")
        if restored is not None:
            document, created_new = restored
            if created_new:
                return _Outcome("created", source_key, "created", document.id)
            return _Outcome("unchanged", source_key, existing.outcome, document.id, warning)
        return _Outcome("unchanged", source_key, existing.outcome, existing.document_id, warning)
    return _place_invoice(
        db,
        user_id=user_id,
        taxpayer_nif=taxpayer_nif,
        invoice=invoice,
        known=known,
        edits=edits,
        source_key=source_key,
        payload=payload,
        link=None,
    )


def is_unplaced(link: EfaturaLink) -> bool:
    """A link whose invoice was not stored because several receipts could be it.

    Every pull examines it again, so it holds until the user resolves the clash.
    """
    return link.outcome == "ambiguous_duplicate" and not link.document_id


def _place_invoice(
    db: Session,
    *,
    user_id: str,
    taxpayer_nif: str,
    invoice: EFaturaInvoice,
    known: set[_KnownInvoice],
    edits: _UserEdits,
    source_key: str,
    payload: str,
    link: Optional[EfaturaLink],
) -> _Outcome:
    """Store, link or hold an invoice no placed link holds. ``link`` is an unplaced one to rewrite."""

    def record(**fields) -> None:
        if link is None:
            _add_link(db, user_id=user_id, source_key=source_key, payload=payload, **fields)
            return
        for name, value in fields.items():
            setattr(link, name, value)
        link.payload_json = payload
        link.updated_at = datetime.utcnow()

    role = _role(invoice, taxpayer_nif)
    skip = _skip_reason(invoice, role)
    if skip is not None:
        record(
            role=role,
            outcome=skip,
            document_id=None,
            fiscal_status=invoice.fiscal_status,
            warning=None,
        )
        return _Outcome("skipped", source_key, skip)

    matches = _match_documents(db, user_id, invoice, edits)
    if len(matches) > 1:
        ids = ", ".join(sorted(document.id for document in matches))
        warning = f"Several receipts match this e-Fatura document: {ids}"
        record(
            role=role,
            outcome="ambiguous_duplicate",
            document_id=None,
            fiscal_status=invoice.fiscal_status,
            warning=warning,
        )
        return _Outcome("skipped", source_key, "ambiguous_duplicate", warning=warning)

    if len(matches) == 1:
        # A concurrent retype holds this row lock. Re-read the row after it
        # commits, so an NC scan is not linked to an FT.
        _lock_documents_then_links(db, [matches[0].id], [])
        db.refresh(matches[0])
        if not _type_compatible(matches[0], invoice):
            matches = []

    if len(matches) == 1 and not _matched_same_invoice(matches[0], invoice, edits):
        # A loose match must not swallow a different invoice. Store it instead.
        matches = []

    review_warning = None
    if len(matches) == 1:
        _release_loose_links(db, matches[0], invoice, edits, known)
        review_warning = _unsafe_link_warning(db, matches[0], invoice, known)
        if review_warning is not None:
            matches = []

    if len(matches) == 1:
        document = matches[0]
        hidden = document.deleted_at is not None
        warning = _HIDDEN_WARNING if hidden else _LINKED_WARNING
        outcome = "linked_hidden" if hidden else "linked_existing"
        record(
            role=role,
            outcome=outcome,
            document_id=document.id,
            fiscal_status=invoice.fiscal_status,
            warning=warning,
        )
        log_event(
            db,
            entity_type="document",
            entity_id=document.id,
            user_id=user_id,
            action="efatura_duplicate",
            source="efatura",
            changes={
                "source_key": {"old": None, "new": source_key},
                "fields_copied": {"old": None, "new": False},
            },
        )
        drop_accepted_series_mismatch(db, document, invoice.document_type, source="efatura")
        return _Outcome("linked", source_key, outcome, document.id, warning)

    # A user-deleted AT row stays deleted, including when this invoice arrives
    # under a new source key. This is the same identity check as _place_at_invoice.
    identity = at_invoice_identity(
        invoice.issuer_nif, _stored_type(invoice), invoice.invoice_number
    )
    deleted = _identity_row(db, user_id, identity, live=False)
    if deleted is not None:
        if link is not None:
            record(
                role=role,
                outcome="created",
                document_id=deleted.id,
                fiscal_status=invoice.fiscal_status,
                warning=None,
            )
        return _Outcome("unchanged", source_key, "unchanged")
    # Only an edited row whose own invoice another row holds keeps this
    # identity unmatched. Inserting would hit the unique index silently.
    holder = _identity_row(db, user_id, identity, live=True)
    if holder is not None:
        warning = (
            f"Not stored: receipt {holder.id} has this e-Fatura document's number after a "
            "user edit, and another row holds the invoice it came from. Review both."
        )
        record(
            role=role,
            outcome="ambiguous_duplicate",
            document_id=None,
            fiscal_status=invoice.fiscal_status,
            warning=warning,
        )
        return _Outcome("skipped", source_key, "ambiguous_duplicate", warning=warning)

    if review_warning is None:
        review_warning = _similar_scan_warning(db, user_id, invoice) or _edited_number_warning(
            db, user_id, invoice, edits
        )
    document = _new_purchase(db, user_id=user_id, source_key=source_key, invoice=invoice)
    record(
        role=role,
        outcome="created",
        document_id=document.id,
        fiscal_status=invoice.fiscal_status,
        warning=review_warning,
    )
    return _Outcome("created", source_key, "created", document.id, review_warning)


def _prepare_identity_text(value: Optional[str]) -> str:
    """º becomes °, NFKC, NBSP becomes a space, outer trim, inner whitespace runs become one space."""
    text = unicodedata.normalize("NFKC", (value or "").replace("\u00ba", "\u00b0"))
    text = text.replace("\u00a0", " ").replace("\u202f", " ").replace("\u2007", " ").replace("\u2009", " ")
    text = text.strip()
    text = re.sub(r"\s+", " ", text)
    return text.casefold()


def normalise_nif(value: Optional[str]) -> str:
    """NIF identity. A leading PT is removed only when a digit or space follows it.

    Every remaining space is removed. A NIF is digits, so ``123 456 002`` is
    ``123456002``. Spaces in an invoice number are a different rule.
    """
    text = _prepare_identity_text(value)
    if text.startswith("pt") and (len(text) == 2 or text[2] == " " or text[2].isdigit()):
        text = text[2:].lstrip()
    return text.replace(" ", "")


def normalise_invoice_number(value: Optional[str]) -> str:
    """Number identity, built from parse_document_number, the series check's parse.

    'FTA/5' and 'FT A/5' are both FT, series A, sequence 5: 'ft A/5'. The
    type code ignores case and the series does not, so 'FT a/5' is
    'ft a/5', a different invoice. Inner spaces stay, collapsed to one, and
    the spaces next to '/' go. Leading zeros come off only the sequence after
    the last '/'. 'FT A1/005' and 'FT A1/5' match. 'FT A01/5' and 'FT A1/5'
    do not. 'FT -A/5' keeps its '-'.
    """
    parsed = parse_document_number(value)
    body = parsed.series if parsed.seq is None else f"{parsed.series}/{parsed.seq}"
    if parsed.code is None:
        return body
    return f"{parsed.code.lower()} {body}".rstrip()


def _scan_number(value: Optional[str]) -> str:
    """A looser key a scan may link on: case folded, leading series marks dropped.

    'ft a/5' and 'FT -A/5' share it with 'FT A/5'. It is only used when no
    number matches exactly and no other known AT invoice shares the key.
    """
    parsed = parse_document_number(value)
    series = re.sub(r"^[\W_]+", "", parsed.series)
    body = series if parsed.seq is None else f"{series}/{parsed.seq}"
    head = f"{parsed.code.lower()} " if parsed.code else ""
    return f"{head}{body}".strip().casefold()


def _glue_key(value: Optional[str]) -> str:
    """The scan key with every space before the sequence removed.

    Every way of reading a number that lost its spaces shares it:
    'FRA2026/12', 'FRA 2026/12' and 'FR A2026/12' are all 'fra2026/12'.
    """
    return _scan_number(value).replace(" ", "")


def _reads_two_ways(value: Optional[str]) -> bool:
    """True when the code is glued to two or more characters.

    'FRA2026/12' can be FR series A2026 or the vendor code FRA with series
    2026. 'FTA/5' has one glued letter and only reads as FT series A.
    """
    return len(parse_document_number(value).glued_run) >= 2


def _series_case_kept(value: Optional[str]) -> bool:
    """True when the number shows its series' case was not folded away.

    An upper case letter in the series shows it. So does a type code written
    as AT writes it: 'FT a/5' kept its case. The type code ignores case, so a
    capital in it is no evidence otherwise: 'Ft a/5' reads like 'ft a/5'.
    """
    parsed = parse_document_number(value)
    if any(ch.isupper() for ch in parsed.series):
        return True
    if parsed.code is None:
        return False
    return "".join(ch for ch in fold_series_text(value) if ch.isalpha())[:2] == parsed.code


def at_invoice_identity(
    vendor_nif: Optional[str],
    document_type: Optional[str],
    invoice_number: Optional[str],
) -> str:
    """One key for an AT invoice, shared by a doc-key link and an ATCUD link.

    NIF, type and number are normalised the same way import matching compares them.
    """
    kind = (document_type or "").strip().upper()
    return f"{normalise_nif(vendor_nif)}|{kind}|{normalise_invoice_number(invoice_number)}"


def _stored_type(invoice: EFaturaInvoice) -> str:
    if invoice.document_type in _CONCRETE_AT_TYPES:
        return invoice.document_type
    return "unclassified"


def _new_purchase(
    db: Session,
    *,
    user_id: str,
    source_key: str,
    invoice: EFaturaInvoice,
    review_from: Optional[Document] = None,
) -> Document:
    status = "needs_review"
    deductible_pct_override = None
    # A confirmed scan keeps its category and deductible review. An unconfirmed
    # scan does not: the AT row's category stays empty, matching migration 011.
    if review_from is not None and review_from.status in ("ready", "accountant_review"):
        status = review_from.status
        expense_category = review_from.expense_category
        irs_sector = review_from.irs_sector
        deductible_pct_override = review_from.deductible_pct_override
    elif review_from is not None:
        expense_category = None
        irs_sector = None
    else:
        expense_category, irs_sector = categorize_document(invoice.issuer_name, invoice.issuer_nif)
    document = Document(
        id=str(uuid.uuid4()),
        user_id=user_id,
        status=status,
        storage_key=f"efatura/{user_id}/{source_key}",
        original_filename=_safe_filename(invoice.invoice_number),
        mime_type="application/vnd.invoflow.efatura+json",
        file_size=None,
        vendor_nif=invoice.issuer_nif,
        vendor_name=invoice.issuer_name,
        invoice_number=invoice.invoice_number,
        document_type=_stored_type(invoice),
        at_document_type=invoice.document_type,
        at_invoice_identity=at_invoice_identity(
            invoice.issuer_nif, _stored_type(invoice), invoice.invoice_number
        ),
        document_date=invoice.issue_date,
        net_amount=_non_negative(invoice.net_total),
        gross_amount=_non_negative(invoice.gross_total),
        vat_amount=_iva_amount(invoice),
        vat_rate=_single_vat_rate(invoice),
        ocr_confidence=None,
        ocr_raw_response='{"source":"efatura"}',
        deductible_pct_override=deductible_pct_override,
        expense_category=expense_category,
        irs_sector=irs_sector,
    )
    db.add(document)
    db.flush()
    log_event(
        db,
        entity_type="document",
        entity_id=document.id,
        user_id=user_id,
        action="create",
        source="efatura",
    )
    log_auto_categorize(
        db,
        document_id=document.id,
        user_id=user_id,
        expense_category=expense_category,
        irs_sector=irs_sector,
    )
    return document


def _add_link(
    db: Session,
    *,
    user_id: str,
    source_key: str,
    role: str,
    outcome: str,
    document_id: Optional[str],
    fiscal_status: str,
    warning: Optional[str],
    payload: str,
) -> EfaturaLink:
    link = EfaturaLink(
        id=str(uuid.uuid4()),
        user_id=user_id,
        source_key=source_key,
        role=role,
        outcome=outcome,
        document_id=document_id,
        fiscal_status=fiscal_status,
        warning=warning,
        payload_json=payload,
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    db.add(link)
    return link


def _retire_printed_pair(db: Session, document_id: Optional[str], arriving_type: Optional[str]) -> None:
    """A refreshed e-Fatura snapshot is still an AT pair, so the printed flag ends."""
    if not document_id:
        return
    document = db.get(Document, document_id)
    if document is None:
        return
    drop_accepted_series_mismatch(db, document, arriving_type, source="efatura")


_LINKED_SCAN_OUTCOMES = frozenset({"linked_existing", "linked_hidden"})


def _is_scan(document: Document) -> bool:
    """A photo or PDF, not the AT row this importer stores."""
    if (document.mime_type or "").startswith("application/vnd.invoflow.efatura"):
        return False
    raw = document.ocr_raw_response or ""
    return '"source":"efatura"' not in raw and '"source": "efatura"' not in raw


def _visible_link_target(db: Session, link: EfaturaLink) -> Optional[Document]:
    if not link.document_id:
        return None
    document = db.get(Document, link.document_id)
    if document is None or document.deleted_at is not None:
        return None
    return document


def _identity_row(
    db: Session,
    user_id: str,
    identity: str,
    *,
    live: bool,
) -> Optional[Document]:
    query = db.query(Document).filter(
        Document.user_id == user_id,
        Document.at_invoice_identity == identity,
    )
    if live:
        query = query.filter(Document.deleted_at.is_(None))
    else:
        query = query.filter(Document.deleted_at.isnot(None))
    return query.order_by(Document.created_at.asc()).with_for_update().first()


def _place_at_invoice(
    db: Session,
    link: EfaturaLink,
    invoice: EFaturaInvoice,
    scan: Optional[Document],
) -> tuple[Document, bool]:
    """Return the one AT row for this invoice, creating it only when none exists.

    A deleted AT row stays deleted. A second link for the same nif, type and
    number attaches to the row the first link already has. ``created`` is true
    only when this call inserted that row.
    """
    identity = at_invoice_identity(invoice.issuer_nif, _stored_type(invoice), invoice.invoice_number)
    live = _identity_row(db, link.user_id, identity, live=True)
    if live is not None:
        return live, False
    deleted = _identity_row(db, link.user_id, identity, live=False)
    if deleted is not None:
        return deleted, False
    try:
        with db.begin_nested():
            document = _new_purchase(
                db,
                user_id=link.user_id,
                source_key=link.source_key,
                invoice=invoice,
                review_from=scan,
            )
    except IntegrityError:
        db.expire_all()
        live = _identity_row(db, link.user_id, identity, live=True)
        if live is not None:
            return live, False
        deleted = _identity_row(db, link.user_id, identity, live=False)
        if deleted is not None:
            return deleted, False
        raise
    return document, True


def _log_unlink(
    db: Session,
    scan: Document,
    at_row: Document,
    source_key: str,
    audit_source: str,
) -> None:
    log_event(
        db,
        entity_type="document",
        entity_id=scan.id,
        user_id=scan.user_id,
        action="efatura_unlink",
        source=audit_source,
        changes={
            "efatura_document_id": {"old": scan.id, "new": at_row.id},
            "source_key": {"old": None, "new": source_key},
            "invoice_number": {"old": scan.invoice_number, "new": at_row.invoice_number},
        },
    )


def restore_orphaned_link(
    db: Session,
    link: EfaturaLink,
    invoice: EFaturaInvoice,
    *,
    audit_source: str,
    write_audit: bool = True,
) -> Optional[tuple[Document, bool]]:
    """Move one link off a deleted scan onto the single AT row for that invoice.

    A live target is left alone. A deleted e-Fatura document stays deleted:
    only a deleted scan is restored. Returns ``(row, created_new)``.
    """
    if _visible_link_target(db, link) is not None:
        return None
    if link.outcome not in _LINKED_SCAN_OUTCOMES and link.outcome != "created":
        return None
    previous = db.get(Document, link.document_id) if link.document_id else None
    if previous is None or previous.deleted_at is None or not _is_scan(previous):
        return None
    role: PartyRole = link.role if link.role in ("acquirer", "issuer", "not_party") else "acquirer"
    reason = _skip_reason(invoice, role)
    if reason == "cancelled":
        logger.warning("e-Fatura link %s skipped; invoice is cancelled", link.id)
        return None
    if reason is not None:
        return None
    document, created_new = _place_at_invoice(db, link, invoice, previous)
    link.document_id = document.id
    link.outcome = "created"
    link.warning = None
    link.updated_at = datetime.utcnow()
    if created_new and write_audit:
        _log_unlink(db, previous, document, link.source_key, audit_source)
    return document, created_new


def detach_deleted_scan(db: Session, document: Document) -> None:
    """Deleting a linked scan must not drop the AT invoice from the totals.

    Every link on the scan is moved. Links for the same invoice share one AT
    row, and the scan gets one ``efatura_unlink`` entry.
    """
    if document.deleted_at is None or not _is_scan(document):
        return
    _align_edited_at_rows(db, document.user_id, _user_edits(db, document.user_id))
    links = (
        db.query(EfaturaLink)
        .filter(
            EfaturaLink.user_id == document.user_id,
            EfaturaLink.document_id == document.id,
        )
        .order_by(EfaturaLink.id)
        .with_for_update()
        .all()
    )
    moved_to: Optional[Document] = None
    source_key = ""
    for link in links:
        try:
            invoice = _parse_invoice(json.loads(link.payload_json))
        except (TypeError, ValueError, json.JSONDecodeError):
            logger.warning(
                "e-Fatura link %s skipped; payload is not readable",
                link.id,
            )
            continue
        restored = restore_orphaned_link(
            db, link, invoice, audit_source="user", write_audit=False
        )
        if restored is None:
            continue
        row, _created_new = restored
        if moved_to is None:
            moved_to = row
            source_key = link.source_key
    if moved_to is not None:
        _log_unlink(db, document, moved_to, source_key, "user")


_sqlstate = sqlstate


def is_hold_timeout(exc: BaseException) -> bool:
    """True when the server ended an account-lock holder: statement or idle timeout."""
    return is_interrupted(exc)


def is_pg_deadlock(exc: BaseException) -> bool:
    """True for Postgres deadlock (40P01) and serialization failure (40001)."""
    orig = getattr(exc, "orig", None)
    if _sqlstate(exc) in {"40P01", "40001"}:
        return True
    return type(orig).__name__ in {"DeadlockDetected", "SerializationFailure"}


def _lock_documents_then_links(db: Session, document_ids, link_ids) -> None:
    """Canonical lock order: document ids ascending, then link ids ascending."""
    for document_id in sorted({document_id for document_id in document_ids if document_id}):
        db.query(Document).filter(Document.id == document_id).with_for_update().one()
    for link_id in sorted({link_id for link_id in link_ids if link_id}):
        db.query(EfaturaLink).filter(EfaturaLink.id == link_id).with_for_update().one()


def _source_key(invoice: EFaturaInvoice) -> str:
    if invoice.atcud:
        return f"atcud:{invoice.atcud}"
    number = invoice.invoice_number.strip().lower()
    return f"doc:{invoice.issuer_nif}:{invoice.document_type}:{number}"


def _link_by_key(db: Session, user_id: str, source_key: str) -> Optional[EfaturaLink]:
    return (
        db.query(EfaturaLink)
        .filter(EfaturaLink.user_id == user_id, EfaturaLink.source_key == source_key)
        .one_or_none()
    )


def _resolve_source_key(
    db: Session, user_id: str, invoice: EFaturaInvoice
) -> tuple[str, Optional[EfaturaLink]]:
    """The link key for this invoice and the link that already holds it.

    A doc key lowercases the number, so 'FT A/5' and 'FT a/5' share one. When
    that key holds a different invoice, this one keeps its number's case.
    """
    source_key = _source_key(invoice)
    existing = _link_by_key(db, user_id, source_key)
    if invoice.atcud or existing is None:
        return source_key, existing
    payload = _payload_number(existing)
    if payload is None or normalise_invoice_number(payload[1]) == normalise_invoice_number(
        invoice.invoice_number
    ):
        return source_key, existing
    exact_key = f"doc:{invoice.issuer_nif}:{invoice.document_type}:{invoice.invoice_number.strip()}"
    return exact_key, _link_by_key(db, user_id, exact_key)


def _role(invoice: EFaturaInvoice, taxpayer_nif: str) -> PartyRole:
    if invoice.acquirer_nif == taxpayer_nif:
        return "acquirer"
    if invoice.issuer_nif == taxpayer_nif:
        return "issuer"
    return "not_party"


def _iva_lines(invoice: EFaturaInvoice) -> list[VatLine]:
    return [line for line in invoice.lines if line.tax_type == "IVA"]


def _iva_sum(invoice: EFaturaInvoice) -> Optional[Decimal]:
    lines = _iva_lines(invoice)
    if not lines:
        return None
    return sum((line.tax for line in lines), Decimal("0"))


def _iva_amount(invoice: EFaturaInvoice) -> Decimal:
    total = _iva_sum(invoice)
    if total is None:
        return Decimal("0.00")
    return total.quantize(_CENT)


def _single_vat_rate(invoice: EFaturaInvoice) -> Optional[Decimal]:
    taxed = [line for line in _iva_lines(invoice) if line.tax > 0]
    if len(taxed) == 1 and taxed[0].percentage is not None:
        return taxed[0].percentage.quantize(_CENT)
    return None


def _amounts_missing(invoice: EFaturaInvoice) -> bool:
    return invoice.gross_total is None and invoice.net_total is None and _iva_sum(invoice) is None


def _skip_reason(invoice: EFaturaInvoice, role: PartyRole) -> Optional[str]:
    if role == "issuer":
        return "issuer"
    if role == "not_party":
        return "not_party"
    if invoice.fiscal_status == "cancelled":
        return "cancelled"
    if invoice.document_type == "NC":
        return "credit_note"
    iva = _iva_sum(invoice)
    if iva is not None and iva < 0:
        return "negative_iva"
    if _amounts_missing(invoice):
        return "incomplete"
    storable = invoice.document_type in _STORABLE_TYPES or invoice.document_type in _REVIEW_TYPES
    if not storable or invoice.fiscal_status not in _STORABLE_FISCAL:
        return "not_storable"
    return None


_INVOICE_FAMILY = frozenset({"FT", "FS", "FR"})


def _type_compatible(document: Document, invoice: EFaturaInvoice) -> bool:
    """An imported FT must not link to an NC or ND row.

    Unclassified rows still match. FT, FS and FR match each other. NC matches
    NC and ND matches ND.
    """
    stored = (document.document_type or "unclassified").strip().upper()
    incoming = (invoice.document_type or "").strip().upper()
    if stored in ("", "UNCLASSIFIED"):
        return True
    if stored in _INVOICE_FAMILY and incoming in _INVOICE_FAMILY:
        return True
    return stored == incoming


def _matched_same_invoice(document: Document, invoice: EFaturaInvoice, edits: _UserEdits) -> bool:
    """A numbered row links only when it is this invoice.

    An unnumbered scan matched by date and amount stays a link. ATCUD is the
    same invoice even when the printed number differs. A scan may also match
    on the looser scan key. A different number is stored on its own row
    instead of being reported as a link and dropped. An AT row is compared on
    AT's number, not on a user's edit of it.
    """
    if invoice.atcud and _qr_atcud(document) == invoice.atcud:
        return True
    printed = _at_value(document, edits, "invoice_number")
    if not (printed or "").strip():
        return True
    if normalise_nif(_at_value(document, edits, "vendor_nif")) != normalise_nif(invoice.issuer_nif):
        return False
    if normalise_invoice_number(printed) == normalise_invoice_number(invoice.invoice_number):
        return True
    return _is_scan(document) and _scan_number(printed) == _scan_number(invoice.invoice_number)


_KEY_FIELDS = ("vendor_nif", "document_type", "invoice_number")
_AMOUNT_FIELDS = ("net_amount", "vat_amount", "gross_amount")
# Fields a pull matches on, through _match_documents and _UserEdits.
MATCHED_FIELDS = frozenset({*_KEY_FIELDS, *_AMOUNT_FIELDS, "document_date"})


@dataclass(frozen=True)
class _UserEdits:
    """What users changed on this account's documents, read from the update audit entries.

    ``first_values`` maps a document id to each identity field's value before
    its first user edit. On an AT row that is AT's value: the row's figures
    belong to the invoice those values name. ``amount_edits`` maps a document
    id to the times a user changed its net, VAT or gross amount.
    """

    first_values: dict[str, dict[str, Optional[str]]]
    amount_edits: dict[str, tuple[datetime, ...]]

    def amounts_edited_since(self, document_id: str, since: Optional[datetime]) -> bool:
        return any(since is None or at >= since for at in self.amount_edits.get(document_id, ()))


def _user_edits(db: Session, user_id: str) -> _UserEdits:
    first_values: dict[str, dict[str, Optional[str]]] = {}
    amount_edits: dict[str, list[datetime]] = {}
    for audit in (
        db.query(AuditLog)
        .filter(
            AuditLog.user_id == user_id,
            AuditLog.entity_type == "document",
            AuditLog.action == "update",
            AuditLog.source == "user",
        )
        .order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
    ):
        try:
            changes = json.loads(audit.changes_json or "")
        except (TypeError, ValueError):
            continue
        if not isinstance(changes, dict):
            continue
        for field in _KEY_FIELDS:
            change = changes.get(field)
            if isinstance(change, dict):
                first_values.setdefault(audit.entity_id, {}).setdefault(field, change.get("old"))
        if any(field in changes for field in _AMOUNT_FIELDS):
            amount_edits.setdefault(audit.entity_id, []).append(audit.created_at)
    return _UserEdits(
        first_values=first_values,
        amount_edits={key: tuple(times) for key, times in amount_edits.items()},
    )


def _at_value(document: Document, edits: _UserEdits, field: str) -> Optional[str]:
    """The field as AT gave it on an AT row, and as stored on a scan.

    A user may correct a scan's OCR, so a scan is matched on what the user typed.
    An AT row's figures stay AT's whatever its number says, so it is matched on
    AT's value.
    """
    first = {} if _is_scan(document) else edits.first_values.get(document.id, {})
    if field in first:
        return first[field]
    return getattr(document, field)


def _held_identity(document: Document, edits: _UserEdits) -> str:
    """The identity of the AT invoice whose figures this AT row holds."""
    return at_invoice_identity(
        _at_value(document, edits, "vendor_nif"),
        _at_value(document, edits, "document_type"),
        _at_value(document, edits, "invoice_number"),
    )


def _align_edited_at_rows(db: Session, user_id: str, edits: _UserEdits) -> None:
    """Point each user-edited AT row's identity back at the invoice it holds.

    PATCH stores the identity of the edited number, which can take the slot of
    another AT invoice. The row's number and amounts stay as the user saved them.
    An identity another live row holds is left alone and logged. Rows that
    swap identities are written through NULL, so the unique index never sees
    two live rows with one identity. Then an invoice that main's lowercased
    doc key wrote over this row's link is split off to its own row. A second
    run writes nothing.
    """
    if not edits.first_values:
        return
    rows = [
        row
        for row in db.query(Document)
        .filter(Document.user_id == user_id, Document.id.in_(list(edits.first_values)))
        .order_by(Document.id)
        .all()
        if not _is_scan(row)
    ]
    wanted = {
        row.id: _held_identity(row, edits)
        for row in rows
        if row.at_invoice_identity != _held_identity(row, edits)
    }
    if wanted:
        _rekey(db, user_id, {row.id: row for row in rows}, wanted)
    for row in rows:
        if row.deleted_at is None and row.at_invoice_identity == _held_identity(row, edits):
            _split_overwritten_links(db, row, edits)
    db.flush()


def _rekey(db: Session, user_id: str, rows: dict[str, Document], wanted: dict[str, str]) -> None:
    holders: dict[str, str] = {
        document_id: identity
        for document_id, identity in db.query(Document.id, Document.at_invoice_identity).filter(
            Document.user_id == user_id,
            Document.deleted_at.is_(None),
            Document.at_invoice_identity.isnot(None),
        )
    }
    live = {document_id for document_id, row in rows.items() if row.deleted_at is None}
    while True:
        final = {**holders, **{key: value for key, value in wanted.items() if key in live}}
        owners: dict[str, list[str]] = {}
        for document_id, identity in final.items():
            owners.setdefault(identity, []).append(document_id)
        blocked = {
            document_id
            for ids in owners.values()
            if len(ids) > 1
            for document_id in ids
            if document_id in wanted
        }
        if not blocked:
            break
        for document_id in sorted(blocked):
            logger.warning(
                "e-Fatura row %s keeps identity %s; another row holds %s",
                document_id,
                rows[document_id].at_invoice_identity,
                wanted[document_id],
            )
            del wanted[document_id]
    if not wanted:
        return
    _lock_documents_then_links(db, list(wanted), [])
    for document_id in wanted:
        rows[document_id].at_invoice_identity = None
    db.flush()
    for document_id, identity in wanted.items():
        rows[document_id].at_invoice_identity = identity
    db.flush()


def _split_overwritten_links(db: Session, row: Document, edits: _UserEdits) -> None:
    """Move off an invoice whose payload main wrote over this row's doc-key link.

    Main's doc key lowercased the number, so 'FT a/5' could overwrite the link
    of the 'FT A/5' row. Migration 014 split these off unedited rows. On an
    edited row the audit's first number tells the two apart. A link that
    was matched on the edited number, not the row's AT number, moves too.
    """
    held_number = (_at_value(row, edits, "invoice_number") or "").strip().lower()
    held_key = (
        normalise_nif(_at_value(row, edits, "vendor_nif")),
        normalise_invoice_number(_at_value(row, edits, "invoice_number")),
    )
    links = (
        db.query(EfaturaLink)
        .filter(EfaturaLink.document_id == row.id)
        .order_by(EfaturaLink.id)
        .with_for_update()
        .all()
    )
    for link in links:
        try:
            other = _parse_invoice(json.loads(link.payload_json))
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        overwritten = (link.source_key or "").startswith("doc:") and (
            other.invoice_number.strip().lower() == held_number
        )
        # An AT row is linked only on its own AT number. A link on another
        # number was matched on the user's edit, by main's relink or by a
        # PATCH that landed mid-pull before the account lock.
        matched_on_edit = link.outcome in _LINKED_SCAN_OUTCOMES and (
            normalise_nif(other.issuer_nif),
            normalise_invoice_number(other.invoice_number),
        ) != held_key
        if not (overwritten or matched_on_edit):
            continue
        if at_invoice_identity(other.issuer_nif, _stored_type(other), other.invoice_number) == row.at_invoice_identity:
            continue
        target, _created = _place_at_invoice(db, link, other, None)
        link.document_id = target.id
        link.outcome = "created"
        link.warning = (
            f"Split off receipt {row.id}: a user edited its number, and its figures "
            "are another e-Fatura document's. Review both."
        )
        link.updated_at = datetime.utcnow()
        _log_unlink(db, row, target, link.source_key, "efatura")


def _edited_number_warning(
    db: Session, user_id: str, invoice: EFaturaInvoice, edits: _UserEdits
) -> Optional[str]:
    """A live AT row a user renumbered to this invoice's number, or None.

    Its figures are another invoice's, so this invoice is not linked to it.
    """
    nif = normalise_nif(invoice.issuer_nif)
    number = normalise_invoice_number(invoice.invoice_number)
    for document in (
        db.query(Document)
        .filter(
            Document.user_id == user_id,
            Document.deleted_at.is_(None),
            Document.id.in_(list(edits.first_values)),
        )
        .order_by(Document.created_at.asc(), Document.id.asc())
    ):
        if _is_scan(document):
            continue
        shown = (normalise_nif(document.vendor_nif), normalise_invoice_number(document.invoice_number))
        held = (
            normalise_nif(_at_value(document, edits, "vendor_nif")),
            normalise_invoice_number(_at_value(document, edits, "invoice_number")),
        )
        if shown == (nif, number) and held != shown:
            return (
                f"Receipt {document.id} shows this e-Fatura document's number after a user "
                "edit, but its figures are another document's. Review both."
            )
    return None


@dataclass(frozen=True)
class _KnownInvoice:
    nif: str
    number: str
    glue: str


def _known_invoice(nif: Optional[str], number: Optional[str]) -> Optional[_KnownInvoice]:
    if not (number or "").strip():
        return None
    return _KnownInvoice(normalise_nif(nif), normalise_invoice_number(number), _glue_key(number))


def _known_at_invoices(
    db: Session, user_id: str, invoices: Sequence[EFaturaInvoice], edits: _UserEdits
) -> set[_KnownInvoice]:
    """Every AT invoice this account has seen: this pull, AT rows and link payloads."""
    known: set[_KnownInvoice] = set()
    for invoice in invoices:
        entry = _known_invoice(invoice.issuer_nif, invoice.invoice_number)
        if entry:
            known.add(entry)
    for document in db.query(Document).filter(Document.user_id == user_id).all():
        if _is_scan(document):
            continue
        entry = _known_invoice(
            _at_value(document, edits, "vendor_nif"), _at_value(document, edits, "invoice_number")
        )
        if entry:
            known.add(entry)
    for link in db.query(EfaturaLink).filter(EfaturaLink.user_id == user_id).all():
        payload = _payload_number(link)
        if payload is not None:
            entry = _known_invoice(*payload)
            if entry:
                known.add(entry)
    return known


def _payload_number(link: EfaturaLink) -> Optional[tuple[Optional[str], Optional[str]]]:
    try:
        payload = json.loads(link.payload_json or "")
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    nif, number = payload.get("issuer_nif"), payload.get("invoice_number")
    if not isinstance(nif, str) or not isinstance(number, str):
        return None
    return nif, number


def _unsafe_link_warning(
    db: Session,
    document: Document,
    invoice: EFaturaInvoice,
    known: set[_KnownInvoice],
) -> Optional[str]:
    """Why this scan must not be linked to this invoice, or None.

    A scan already linked to a different AT invoice is not linked to a second
    one. A scan whose number matched only on the looser key, does not show
    its series' case, or has its code glued to two or more characters is not
    linked when another AT invoice from the same supplier reads the same with
    its spaces and case dropped. The invoice is then stored on its own row
    for review.
    """
    if not _is_scan(document):
        return None
    if invoice.atcud and _qr_atcud(document) == invoice.atcud:
        return None
    identity = at_invoice_identity(invoice.issuer_nif, _stored_type(invoice), invoice.invoice_number)
    nif = normalise_nif(invoice.issuer_nif)
    number = normalise_invoice_number(invoice.invoice_number)
    for link in db.query(EfaturaLink).filter(EfaturaLink.document_id == document.id).all():
        try:
            linked = _parse_invoice(json.loads(link.payload_json))
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        if at_invoice_identity(linked.issuer_nif, _stored_type(linked), linked.invoice_number) != identity:
            return (
                f"Not linked to receipt {document.id}: it is already linked to another "
                "e-Fatura document. Review both."
            )
    printed = document.invoice_number or ""
    if not printed.strip():
        return None
    exact = normalise_invoice_number(printed) == number and _series_case_kept(printed)
    if exact and not _reads_two_ways(printed):
        return None
    glue = _glue_key(printed)
    for other in known:
        if other.nif == nif and other.number != number and other.glue == glue:
            return (
                f"Not linked to receipt {document.id}: its number could also be another "
                "e-Fatura document from this supplier. Review both."
            )
    return None


def _release_loose_links(
    db: Session,
    document: Document,
    invoice: EFaturaInvoice,
    edits: _UserEdits,
    known: set[_KnownInvoice],
) -> None:
    """Move invoices that match this receipt only on the looser key off it.

    The receipt's number is this invoice's exactly. Each moved invoice goes to
    its AT row, else to the one scan of its own number that can take it, else
    to a new AT row in review with a warning naming the receipt. A link stays
    when a user edited the receipt's amounts after it was made and the amounts
    are not this invoice's: they may be the linked invoice's. The receipt is
    then not linked to this invoice either, and the invoice is held.
    """
    printed = _at_value(document, edits, "invoice_number") or ""
    nif = normalise_nif(_at_value(document, edits, "vendor_nif"))
    number = normalise_invoice_number(printed)
    if _is_scan(document) and not _series_case_kept(printed):
        return
    if nif != normalise_nif(invoice.issuer_nif) or number != normalise_invoice_number(
        invoice.invoice_number
    ):
        return
    links = (
        db.query(EfaturaLink)
        .filter(EfaturaLink.document_id == document.id)
        .order_by(EfaturaLink.id)
        .with_for_update()
        .all()
    )
    for link in links:
        try:
            other = _parse_invoice(json.loads(link.payload_json))
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        if normalise_nif(other.issuer_nif) != nif:
            continue
        if normalise_invoice_number(other.invoice_number) == number:
            continue
        if _scan_number(other.invoice_number) != _scan_number(printed):
            continue
        if other.atcud and _qr_atcud(document) == other.atcud:
            continue
        if _amounts_pin_link(document, link, invoice, edits):
            continue
        identity = at_invoice_identity(other.issuer_nif, _stored_type(other), other.invoice_number)
        if _identity_row(db, document.user_id, identity, live=True) is None:
            scan = _exact_scan(db, document, other, known)
            if scan is not None:
                _move_link_to_scan(db, link, other, document, scan)
                continue
        row, _created = _place_at_invoice(db, link, other, None)
        link.document_id = row.id
        link.outcome = "created"
        link.warning = (
            f"Moved off receipt {document.id}: the receipt's number is another "
            "e-Fatura document. Review both."
        )
        link.updated_at = datetime.utcnow()
        _log_unlink(db, document, row, link.source_key, "efatura")
    db.flush()


def _amounts_pin_link(
    document: Document, link: EfaturaLink, invoice: EFaturaInvoice, edits: _UserEdits
) -> bool:
    if not edits.amounts_edited_since(document.id, link.created_at):
        return False
    vat = document.vat_amount
    return vat is None or Decimal(vat).quantize(_CENT) != _iva_amount(invoice)


def _exact_scan(
    db: Session, left: Document, invoice: EFaturaInvoice, known: set[_KnownInvoice]
) -> Optional[Document]:
    """The one live scan, other than ``left``, that this invoice may link to by its exact number."""
    nif = normalise_nif(invoice.issuer_nif)
    number = normalise_invoice_number(invoice.invoice_number)
    candidates = [
        document
        for document in db.query(Document)
        .filter(
            Document.user_id == left.user_id,
            Document.deleted_at.is_(None),
            Document.id != left.id,
        )
        .order_by(Document.created_at.asc(), Document.id.asc())
        if _is_scan(document)
        and (document.invoice_number or "").strip()
        and normalise_nif(document.vendor_nif) == nif
        and normalise_invoice_number(document.invoice_number) == number
        and _series_case_kept(document.invoice_number)
        and _type_compatible(document, invoice)
    ]
    if len(candidates) != 1:
        return None
    if _unsafe_link_warning(db, candidates[0], invoice, known) is not None:
        return None
    return candidates[0]


def _move_link_to_scan(
    db: Session, link: EfaturaLink, invoice: EFaturaInvoice, left: Document, scan: Document
) -> None:
    _lock_documents_then_links(db, [scan.id], [])
    link.document_id = scan.id
    link.outcome = "linked_existing"
    link.warning = _LINKED_WARNING
    link.updated_at = datetime.utcnow()
    _log_unlink(db, left, scan, link.source_key, "efatura")
    log_event(
        db,
        entity_type="document",
        entity_id=scan.id,
        user_id=scan.user_id,
        action="efatura_duplicate",
        source="efatura",
        changes={
            "source_key": {"old": None, "new": link.source_key},
            "fields_copied": {"old": None, "new": False},
        },
    )
    drop_accepted_series_mismatch(db, scan, invoice.document_type, source="efatura")


_DOCUMENT_ID = re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b")


@dataclass(frozen=True)
class UnplacedInvoice:
    """An AT invoice a pull did not store because of a receipt it names."""

    invoice_number: Optional[str]
    several: bool


def unplaced_invoices(db: Session, user_id: str) -> dict[str, list[UnplacedInvoice]]:
    """Each document an unplaced link names, with the AT invoices it holds back."""
    named: dict[str, list[UnplacedInvoice]] = {}
    for link in (
        db.query(EfaturaLink)
        .filter(
            EfaturaLink.user_id == user_id,
            EfaturaLink.outcome == "ambiguous_duplicate",
            EfaturaLink.document_id.is_(None),
        )
        .order_by(EfaturaLink.created_at.asc(), EfaturaLink.id.asc())
    ):
        payload = _payload_number(link)
        entry = UnplacedInvoice(
            invoice_number=payload[1] if payload else None,
            several=(link.warning or "").startswith("Several receipts match"),
        )
        for document_id in dict.fromkeys(_DOCUMENT_ID.findall(link.warning or "")):
            named.setdefault(document_id, []).append(entry)
    return named


is_scan = _is_scan


def renumbered_at_rows(db: Session, user_id: str) -> dict[str, str]:
    """AT's number for each AT row whose number a user changed, by document id."""
    edits = _user_edits(db, user_id)
    numbers = {
        document_id: first["invoice_number"]
        for document_id, first in edits.first_values.items()
        if first.get("invoice_number")
    }
    if not numbers:
        return {}
    return {
        row.id: numbers[row.id]
        for row in db.query(Document).filter(Document.id.in_(list(numbers)))
        if not _is_scan(row)
        and normalise_invoice_number(row.invoice_number) != normalise_invoice_number(numbers[row.id])
    }


@dataclass(frozen=True)
class IdentityConflict:
    """Two live rows that hold one AT invoice, one of them an AT row a user renumbered."""

    other_id: str
    other_number: Optional[str]
    held_number: Optional[str]
    edited: bool


def identity_conflicts(db: Session, user_id: str) -> dict[str, IdentityConflict]:
    """Rows where an edited AT row could not get its invoice's identity back.

    The other live row has that identity, so both may count the same invoice.
    Neither row is changed: the user decides which one is the duplicate.
    """
    edits = _user_edits(db, user_id)
    if not edits.first_values:
        return {}
    conflicts: dict[str, IdentityConflict] = {}
    for row in (
        db.query(Document)
        .filter(
            Document.user_id == user_id,
            Document.deleted_at.is_(None),
            Document.id.in_(list(edits.first_values)),
        )
        .order_by(Document.created_at.asc(), Document.id.asc())
    ):
        if _is_scan(row):
            continue
        held = _held_identity(row, edits)
        if held == row.at_invoice_identity:
            continue
        other = (
            db.query(Document)
            .filter(
                Document.user_id == user_id,
                Document.deleted_at.is_(None),
                Document.at_invoice_identity == held,
                Document.id != row.id,
            )
            .order_by(Document.created_at.asc(), Document.id.asc())
            .first()
        )
        if other is None:
            continue
        held_number = _at_value(row, edits, "invoice_number")
        conflicts[row.id] = IdentityConflict(other.id, other.invoice_number, held_number, True)
        conflicts.setdefault(other.id, IdentityConflict(row.id, row.invoice_number, held_number, False))
    return conflicts


_REVIEW_RECEIPT = re.compile(r"\b[Rr]eceipt (?P<id>[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\b.*Review both\.$")


def review_receipt_id(warning: Optional[str]) -> Optional[str]:
    """The receipt a review warning names, or None for any other warning."""
    match = _REVIEW_RECEIPT.search(warning or "")
    return match.group("id") if match else None


def _similar_scan_warning(db: Session, user_id: str, invoice: EFaturaInvoice) -> Optional[str]:
    """A live scan whose glued number could also be this invoice, or None.

    Catches a scan that an earlier pull linked to the supplier's other
    invoice: 'FRA2026/12' linked to 'FR A2026/12' before 'FRA 2026/12' arrived.
    """
    nif = normalise_nif(invoice.issuer_nif)
    number = normalise_invoice_number(invoice.invoice_number)
    glue = _glue_key(invoice.invoice_number)
    for document in (
        db.query(Document)
        .filter(Document.user_id == user_id, Document.deleted_at.is_(None))
        .order_by(Document.created_at.asc(), Document.id.asc())
        .all()
    ):
        printed = document.invoice_number or ""
        if not _is_scan(document) or not printed.strip():
            continue
        if normalise_nif(document.vendor_nif) != nif or not _reads_two_ways(printed):
            continue
        if _glue_key(printed) == glue and normalise_invoice_number(printed) != number:
            return (
                f"Receipt {document.id} has a number that could also be this e-Fatura "
                "document. Review both."
            )
    return None


def _match_documents(
    db: Session, user_id: str, invoice: EFaturaInvoice, edits: _UserEdits
) -> list[Document]:
    documents = [
        document
        for document in db.query(Document)
        .filter(Document.user_id == user_id, Document.deleted_at.is_(None))
        .all()
        if _type_compatible(document, invoice)
    ]
    if invoice.atcud:
        by_atcud = [document for document in documents if _qr_atcud(document) == invoice.atcud]
        if by_atcud:
            return by_atcud

    number = normalise_invoice_number(invoice.invoice_number)
    incoming_nif = normalise_nif(invoice.issuer_nif)
    if number:
        by_number = [
            document
            for document in documents
            if normalise_nif(_at_value(document, edits, "vendor_nif")) == incoming_nif
            and _at_value(document, edits, "invoice_number")
            and normalise_invoice_number(_at_value(document, edits, "invoice_number")) == number
        ]
        if by_number:
            return by_number
        loose = _scan_number(invoice.invoice_number)
        by_scan_number = [
            document
            for document in documents
            if _is_scan(document)
            and normalise_nif(document.vendor_nif) == incoming_nif
            and document.invoice_number
            and _scan_number(document.invoice_number) == loose
        ]
        if by_scan_number:
            return by_scan_number

    matched: list[Document] = []
    for document in documents:
        if normalise_nif(document.vendor_nif) != normalise_nif(invoice.issuer_nif):
            continue
        if document.invoice_number and document.invoice_number.strip():
            continue
        if document.document_date != invoice.issue_date:
            continue
        if document.gross_amount is None or invoice.gross_total is None:
            continue
        if abs(Decimal(document.gross_amount) - invoice.gross_total) <= _GROSS_TOLERANCE:
            matched.append(document)
    return matched


def _qr_atcud(document: Document) -> Optional[str]:
    raw = document.ocr_raw_response
    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    qr = payload.get("qr")
    if not isinstance(qr, dict):
        return None
    atcud = qr.get("atcud")
    if isinstance(atcud, str) and atcud:
        return atcud
    return None


def _non_negative(value: Optional[Decimal]) -> Optional[Decimal]:
    if value is None or value < 0:
        return None
    return value.quantize(_CENT)


def _safe_filename(invoice_number: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", invoice_number.strip()) or "invoice"
    suffix = ".efatura"
    return cleaned[: 255 - len(suffix)] + suffix


def _payload(invoice: EFaturaInvoice) -> str:
    return json.dumps(asdict(invoice), default=_json_default, separators=(",", ":"))


def _json_default(value: object) -> str:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(f"Cannot encode {type(value).__name__}")


def _decimal_or_none(value: object) -> Optional[Decimal]:
    if value is None or value == "":
        return None
    return Decimal(str(value))


def _parse_line(row: dict) -> VatLine:
    percentage = row.get("percentage")
    return VatLine(
        tax_type=str(row["tax_type"]),
        region=str(row.get("region") or ""),
        tax_code=str(row.get("tax_code") or ""),
        percentage=None if percentage is None else Decimal(str(percentage)),
        taxable=Decimal(str(row["taxable"])),
        tax=Decimal(str(row["tax"])),
        exemption_code=row.get("exemption_code"),
    )


def _parse_invoice(row: dict) -> EFaturaInvoice:
    if not isinstance(row, dict):
        raise ValueError("e-Fatura fixture row must be an object")
    document_type = row.get("document_type")
    fiscal_status = row.get("fiscal_status")
    if document_type not in _DOCUMENT_TYPES:
        raise ValueError(f"unsupported document type: {document_type}")
    if fiscal_status not in _FISCAL_STATUSES:
        raise ValueError(f"unsupported fiscal status: {fiscal_status}")
    invoice_number = row.get("invoice_number")
    issuer_nif = row.get("issuer_nif")
    if not isinstance(invoice_number, str) or not invoice_number.strip():
        raise ValueError("invoice number is required")
    if not isinstance(issuer_nif, str) or not issuer_nif.strip():
        raise ValueError("issuer NIF is required")
    lines = row.get("lines") or []
    if not isinstance(lines, list):
        raise ValueError("lines must be a list")
    atcud = row.get("atcud")
    issuer_name = row.get("issuer_name")
    acquirer_nif = row.get("acquirer_nif")
    return EFaturaInvoice(
        document_type=document_type,
        invoice_number=invoice_number,
        issue_date=date.fromisoformat(str(row["issue_date"])),
        issuer_nif=issuer_nif,
        acquirer_nif=None if acquirer_nif is None else str(acquirer_nif),
        acquirer_country=row.get("acquirer_country"),
        fiscal_status=fiscal_status,
        lines=tuple(_parse_line(line) for line in lines),
        tax_payable=_decimal_or_none(row.get("tax_payable")),
        net_total=_decimal_or_none(row.get("net_total")),
        gross_total=_decimal_or_none(row.get("gross_total")),
        atcud=None if atcud is None else str(atcud),
        issuer_name=None if issuer_name is None else str(issuer_name),
    )


def _copyable_totals(invoice: EFaturaInvoice) -> Optional[tuple[Decimal, Decimal, Decimal]]:
    net = _non_negative(invoice.net_total)
    gross = _non_negative(invoice.gross_total)
    if net is None or gross is None or _iva_sum(invoice) is None:
        return None
    vat = _iva_amount(invoice)
    if vat < 0:
        return None
    return net, vat, gross


def payload_has_copyable_totals(payload: dict) -> bool:
    """True when the stored consultation has net, VAT and gross to copy."""
    if not isinstance(payload, dict):
        return False
    try:
        invoice = _parse_invoice(payload)
    except (KeyError, TypeError, ValueError):
        return False
    return _copyable_totals(invoice) is not None


def _audit_money(value: object) -> Optional[str]:
    if value is None:
        return None
    return format(Decimal(str(value)).quantize(_CENT), "f")


def link_copy_candidate(payload: dict) -> Optional[dict]:
    """The figures ``copy_link_figures`` would write, or None when it would refuse."""
    try:
        invoice = _parse_invoice(payload)
    except (KeyError, TypeError, ValueError):
        return None
    totals = _copyable_totals(invoice)
    if totals is None:
        return None
    net, vat, gross = totals
    return {
        "vendor_name": invoice.issuer_name,
        "invoice_number": invoice.invoice_number,
        "document_date": invoice.issue_date,
        "net_amount": net,
        "vat_amount": vat,
        "gross_amount": gross,
        "vat_rate": _single_vat_rate(invoice),
    }


def link_copy_still_matches(document: Document, payload: dict) -> bool:
    """True when the receipt still holds exactly what a copy of this payload would write.

    Money and the VAT rate compare as cents. A missing single rate matches only
    a cleared ``vat_rate``. Dates compare as dates.
    """
    try:
        invoice = _parse_invoice(payload)
    except (KeyError, TypeError, ValueError):
        return False
    totals = _copyable_totals(invoice)
    if totals is None:
        return False
    net, vat, gross = totals

    def as_date(value: object) -> Optional[date]:
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        return None

    return (
        document.vendor_name == invoice.issuer_name
        and document.invoice_number == invoice.invoice_number
        and as_date(document.document_date) == invoice.issue_date
        and _audit_money(document.net_amount) == _audit_money(net)
        and _audit_money(document.vat_amount) == _audit_money(vat)
        and _audit_money(document.gross_amount) == _audit_money(gross)
        and _audit_money(document.vat_rate) == _audit_money(_single_vat_rate(invoice))
    )


def copy_link_figures(db: Session, *, user_id: str, link: EfaturaLink) -> Document:
    """Copy issuer name, number, date, net, VAT, gross and the single VAT rate.

    The rate is the percentage of the one taxed IVA line, or None when that
    rate cannot be derived, which clears a rate already on the receipt.
    Refuses when the link has no document, the document is hidden, or the
    payload has no totals. Does not copy the supplier NIF.
    Writes an audit row with source ``efatura`` and the previous values.
    ``import_purchases`` does not call this.
    """
    if link.user_id != user_id or not link.document_id:
        raise CopyRefused("no_document")
    document = db.get(Document, link.document_id)
    if document is None or document.user_id != user_id:
        raise CopyRefused("no_document")
    if document.deleted_at is not None or link.outcome == "linked_hidden":
        raise CopyRefused("hidden")
    try:
        payload = json.loads(link.payload_json)
    except json.JSONDecodeError as exc:
        raise CopyRefused("no_totals") from exc
    if not isinstance(payload, dict):
        raise CopyRefused("no_totals")
    try:
        invoice = _parse_invoice(payload)
    except (KeyError, TypeError, ValueError) as exc:
        raise CopyRefused("no_totals") from exc
    totals = _copyable_totals(invoice)
    if totals is None:
        raise CopyRefused("no_totals")
    net, vat, gross = totals
    before = {
        "vendor_name": document.vendor_name,
        "invoice_number": document.invoice_number,
        "document_date": document.document_date.isoformat() if document.document_date else None,
        "net_amount": _audit_money(document.net_amount),
        "vat_amount": _audit_money(document.vat_amount),
        "gross_amount": _audit_money(document.gross_amount),
        "vat_rate": _audit_money(document.vat_rate),
    }
    rate = _single_vat_rate(invoice)
    document.vendor_name = invoice.issuer_name
    document.invoice_number = invoice.invoice_number
    document.document_date = invoice.issue_date
    document.net_amount = net
    document.vat_amount = vat
    document.gross_amount = gross
    document.vat_rate = rate
    after = {
        "vendor_name": document.vendor_name,
        "invoice_number": document.invoice_number,
        "document_date": document.document_date.isoformat() if document.document_date else None,
        "net_amount": _audit_money(net),
        "vat_amount": _audit_money(vat),
        "gross_amount": _audit_money(gross),
        "vat_rate": _audit_money(rate),
    }
    log_event(
        db,
        entity_type="document",
        entity_id=document.id,
        user_id=user_id,
        action="efatura_copy",
        source="efatura",
        changes={field: {"old": before[field], "new": after[field]} for field in before},
    )
    return document
