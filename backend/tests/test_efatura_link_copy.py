"""GIL-134 and GIL-135. Show a linked e-Fatura document, and copy its figures only when asked."""

import inspect
import io
import json
import uuid
import zipfile

import pytest
from datetime import date, datetime
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.documents import (
    COPY_HIDDEN,
    COPY_NO_LINK,
    COPY_NO_TOTALS,
    build_document_response,
)
from app.models.audit_log import AuditLog
from app.models.efatura import EfaturaLink
from app.services.efatura import (
    CopyRefused,
    EFaturaInvoice,
    VatLine,
    _payload,
    copy_link_figures,
    import_purchases,
)
from tests.test_efatura_import import TAXPAYER, _fixture, _photo, _user

SOURCE_KEY = "doc:500100144:FT:ft a/123"


def _headers(user) -> dict:
    return {"X-Mock-User-Id": user.clerk_id, "X-Mock-User-Email": user.email}


def _money(value) -> Decimal:
    return Decimal(str(value))


def _link(db: Session, user, document, *, outcome: str, source_key: str, invoice: EFaturaInvoice, warning: str | None):
    row = EfaturaLink(
        id=str(uuid.uuid4()),
        user_id=user.id,
        source_key=source_key,
        role="acquirer",
        outcome=outcome,
        document_id=document.id if document is not None else None,
        fiscal_status="normal",
        warning=warning,
        payload_json=_payload(invoice),
    )
    db.add(row)
    db.commit()
    return row


def _invoice(**overrides) -> EFaturaInvoice:
    fields = dict(
        document_type="FT",
        invoice_number="FT A/9",
        issue_date=date(2026, 3, 2),
        issuer_nif="123456789",
        acquirer_nif=TAXPAYER,
        acquirer_country="PT",
        fiscal_status="normal",
        lines=(
            VatLine(
                tax_type="IVA",
                region="PT",
                tax_code="NOR",
                percentage=Decimal("23.00"),
                taxable=Decimal("10.00"),
                tax=Decimal("2.30"),
                exemption_code=None,
            ),
        ),
        tax_payable=Decimal("2.30"),
        net_total=Decimal("10.00"),
        gross_total=Decimal("12.30"),
        issuer_name="Outro Nome",
    )
    fields.update(overrides)
    return EFaturaInvoice(**fields)


def test_import_does_not_copy_and_the_receipt_shows_the_link(client: TestClient, db: Session):
    assert "copy_link_figures" not in inspect.getsource(import_purchases)
    user = _user(db)
    photo = _photo(db, user)
    import_purchases(db, user_id=user.id, taxpayer_nif=TAXPAYER, invoices=_fixture())
    db.commit()

    response = client.get(f"/api/documents/{photo.id}", headers=_headers(user))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["vendor_name"] == "Photo Shop"
    assert body["invoice_number"] == "ft a/123"
    assert _money(body["net_amount"]) == Decimal("80.00")
    assert _money(body["vat_amount"]) == Decimal("1.00")
    assert _money(body["gross_amount"]) == Decimal("99.99")
    assert body["vendor_nif"] == "500100144"
    notice = body["efatura_link"]
    assert notice["outcome"] == "linked_existing"
    assert notice["source_key"] == SOURCE_KEY
    assert "without copying" in notice["warning"]
    assert notice["can_copy"] is True
    assert notice["figures_copied"] is False
    assert "Continente" not in json.dumps(body["vendor_name"])

    listed = client.get("/api/documents", headers=_headers(user))
    row = next(item for item in listed.json()["documents"] if item["id"] == photo.id)
    assert row["efatura_link"]["source_key"] == SOURCE_KEY
    assert row["vendor_name"] == "Photo Shop"
    assert _money(row["gross_amount"]) == Decimal("99.99")


def test_unlinked_receipt_has_no_notice(client: TestClient, db: Session):
    user = _user(db)
    photo = _photo(db, user)
    photo.invoice_number = "ZZ-UNLINKED"
    photo.vendor_nif = "999999990"
    db.commit()

    response = client.get(f"/api/documents/{photo.id}", headers=_headers(user))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["efatura_link"] is None
    assert body["vendor_name"] == "Photo Shop"
    assert body["invoice_number"] == "ZZ-UNLINKED"


def test_copy_writes_the_figures_and_an_efatura_audit(client: TestClient, db: Session):
    user = _user(db)
    photo = _photo(db, user)
    import_purchases(db, user_id=user.id, taxpayer_nif=TAXPAYER, invoices=_fixture())
    db.commit()

    response = client.post(f"/api/documents/{photo.id}/efatura-copy", headers=_headers(user))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["vendor_name"] == "Continente"
    assert body["invoice_number"] == "FT A/123"
    assert body["document_date"] == "2026-01-20"
    assert _money(body["net_amount"]) == Decimal("10.00")
    assert _money(body["vat_amount"]) == Decimal("2.30")
    assert _money(body["gross_amount"]) == Decimal("12.30")
    assert body["vendor_nif"] == "500100144"
    assert body["efatura_link"]["source_key"] == SOURCE_KEY

    db.expire_all()
    audit = (
        db.query(AuditLog)
        .filter(AuditLog.entity_id == photo.id, AuditLog.action == "efatura_copy")
        .one()
    )
    assert audit.source == "efatura"
    changes = json.loads(audit.changes_json)
    assert changes["vendor_name"] == {"old": "Photo Shop", "new": "Continente"}
    assert changes["invoice_number"]["old"] == "ft a/123"
    assert changes["gross_amount"]["old"] == "99.99"
    assert changes["net_amount"]["old"] == "80.00"
    assert changes["vat_amount"]["old"] == "1.00"
    assert changes["vat_rate"] == {"old": "23.00", "new": "23.00"}
    assert body["efatura_link"]["figures_copied"] is True
    assert body["efatura_link"]["can_copy"] is False


def test_copy_does_not_replace_the_supplier_nif(client: TestClient, db: Session):
    user = _user(db)
    photo = _photo(db, user)
    db.commit()
    _link(
        db,
        user,
        photo,
        outcome="linked_existing",
        source_key="atcud:COPY-NIF",
        invoice=_invoice(),
        warning="Linked to an existing receipt without copying e-Fatura figures.",
    )

    response = client.post(f"/api/documents/{photo.id}/efatura-copy", headers=_headers(user))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["vendor_name"] == "Outro Nome"
    assert body["vendor_nif"] == "500100144"
    assert body["invoice_number"] == "FT A/9"


def test_hidden_link_shows_the_warning_and_refuses_the_copy(client: TestClient, db: Session):
    user = _user(db)
    photo = _photo(db, user)
    photo.deleted_at = datetime.utcnow()
    db.commit()
    _link(
        db,
        user,
        photo,
        outcome="linked_hidden",
        source_key="atcud:HIDDEN-1",
        invoice=_invoice(issuer_name="Oculto"),
        warning="Linked to a hidden receipt without restoring it or copying e-Fatura figures.",
    )

    missing = client.get(f"/api/documents/{photo.id}", headers=_headers(user))
    assert missing.status_code == 404

    db.expire_all()
    notice = build_document_response(db.get(type(photo), photo.id), None, db)
    assert notice.vendor_name == "Photo Shop"
    assert notice.gross_amount == Decimal("99.99")
    assert notice.efatura_link is not None
    assert notice.efatura_link.outcome == "linked_hidden"
    assert notice.efatura_link.source_key == "atcud:HIDDEN-1"
    assert "without restoring" in (notice.efatura_link.warning or "")
    assert notice.efatura_link.can_copy is False

    refused = client.post(f"/api/documents/{photo.id}/efatura-copy", headers=_headers(user))
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"] == COPY_HIDDEN
    db.expire_all()
    assert db.get(type(photo), photo.id).vendor_name == "Photo Shop"


def test_copy_refuses_a_payload_without_totals(client: TestClient, db: Session):
    user = _user(db)
    photo = _photo(db, user)
    db.commit()
    _link(
        db,
        user,
        photo,
        outcome="linked_existing",
        source_key="atcud:EMPTY-1",
        invoice=_invoice(lines=(), tax_payable=None, net_total=None, gross_total=None, issuer_name="Sem Totais"),
        warning="Linked to an existing receipt without copying e-Fatura figures.",
    )

    response = client.post(f"/api/documents/{photo.id}/efatura-copy", headers=_headers(user))
    assert response.status_code == 409, response.text
    assert response.json()["detail"] == COPY_NO_TOTALS
    shown = client.get(f"/api/documents/{photo.id}", headers=_headers(user)).json()
    assert shown["vendor_name"] == "Photo Shop"
    assert shown["efatura_link"]["source_key"] == "atcud:EMPTY-1"
    assert shown["efatura_link"]["can_copy"] is False
    assert _money(shown["gross_amount"]) == Decimal("99.99")


def test_copy_refuses_a_receipt_with_no_link(client: TestClient, db: Session):
    user = _user(db)
    photo = _photo(db, user)
    db.commit()

    response = client.post(f"/api/documents/{photo.id}/efatura-copy", headers=_headers(user))
    assert response.status_code == 409, response.text
    assert response.json()["detail"] == COPY_NO_LINK


def test_copy_refuses_a_link_with_no_document(db: Session):
    user = _user(db)
    link = _link(
        db,
        user,
        None,
        outcome="linked_existing",
        source_key="atcud:NO-DOC",
        invoice=_invoice(),
        warning=None,
    )

    with pytest.raises(CopyRefused) as caught:
        copy_link_figures(db, user_id=user.id, link=link)
    assert caught.value.reason == "no_document"


def _rate_line(percentage: str, taxable: str, tax: str) -> VatLine:
    return VatLine(
        tax_type="IVA",
        region="PT",
        tax_code="NOR",
        percentage=Decimal(percentage),
        taxable=Decimal(taxable),
        tax=Decimal(tax),
        exemption_code=None,
    )


def test_copy_replaces_a_stale_vat_rate_and_the_export(client: TestClient, db: Session):
    user = _user(db)
    photo = _photo(db, user)
    photo.document_type = "FT"
    db.commit()
    assert photo.vat_rate == Decimal("23.00")
    _link(
        db,
        user,
        photo,
        outcome="linked_existing",
        source_key="atcud:RATE-6",
        invoice=_invoice(
            invoice_number="FT RED/6",
            issue_date=date(2026, 1, 20),
            issuer_name="Padaria Seis",
            lines=(_rate_line("6.00", "10.00", "0.60"),),
            tax_payable=Decimal("0.60"),
            net_total=Decimal("10.00"),
            gross_total=Decimal("10.60"),
        ),
        warning="Linked to an existing receipt without copying e-Fatura figures.",
    )

    response = client.post(f"/api/documents/{photo.id}/efatura-copy", headers=_headers(user))
    assert response.status_code == 200, response.text
    body = response.json()
    assert _money(body["net_amount"]) == Decimal("10.00")
    assert _money(body["vat_amount"]) == Decimal("0.60")
    assert _money(body["gross_amount"]) == Decimal("10.60")
    assert _money(body["vat_rate"]) == Decimal("6.00")
    assert body["efatura_link"]["figures_copied"] is True
    changes = json.loads(
        db.query(AuditLog)
        .filter(AuditLog.entity_id == photo.id, AuditLog.action == "efatura_copy")
        .one()
        .changes_json
    )
    assert changes["vat_rate"] == {"old": "23.00", "new": "6.00"}

    export = client.get(
        "/api/export",
        params={"period_type": "quarter", "year": 2026, "quarter": 1},
        headers=_headers(user),
    )
    assert export.status_code == 200, export.text
    csv_text = zipfile.ZipFile(io.BytesIO(export.content)).read("summary.csv").decode("utf-8-sig")
    assert "10,00;0,60;10,60;6,00" in csv_text
    assert "10,00;0,60;10,60;23,00" not in csv_text


def test_copy_clears_vat_rate_when_the_invoice_has_no_single_rate(client: TestClient, db: Session):
    user = _user(db)
    photo = _photo(db, user)
    _link(
        db,
        user,
        photo,
        outcome="linked_existing",
        source_key="atcud:TWO-RATES",
        invoice=_invoice(
            lines=(
                _rate_line("23.00", "100.00", "23.00"),
                _rate_line("6.00", "50.00", "3.00"),
            ),
            tax_payable=Decimal("26.00"),
            net_total=Decimal("150.00"),
            gross_total=Decimal("176.00"),
        ),
        warning="Linked to an existing receipt without copying e-Fatura figures.",
    )

    response = client.post(f"/api/documents/{photo.id}/efatura-copy", headers=_headers(user))
    assert response.status_code == 200, response.text
    assert response.json()["vat_rate"] is None
    db.expire_all()
    assert db.get(type(photo), photo.id).vat_rate is None
    changes = json.loads(
        db.query(AuditLog)
        .filter(AuditLog.entity_id == photo.id, AuditLog.action == "efatura_copy")
        .one()
        .changes_json
    )
    assert changes["vat_rate"] == {"old": "23.00", "new": None}


def test_figures_copied_returns_to_false_after_a_later_edit(client: TestClient, db: Session):
    user = _user(db)
    photo = _photo(db, user)
    import_purchases(db, user_id=user.id, taxpayer_nif=TAXPAYER, invoices=_fixture())
    db.commit()
    headers = _headers(user)

    before = client.get(f"/api/documents/{photo.id}", headers=headers).json()
    assert before["efatura_link"]["figures_copied"] is False
    assert before["efatura_link"]["can_copy"] is True

    copied = client.post(f"/api/documents/{photo.id}/efatura-copy", headers=headers)
    assert copied.status_code == 200, copied.text
    assert copied.json()["efatura_link"]["figures_copied"] is True
    assert copied.json()["efatura_link"]["can_copy"] is False

    edited = client.patch(
        f"/api/documents/{photo.id}",
        headers=headers,
        json={"vendor_name": "Nome corrigido"},
    )
    assert edited.status_code == 200, edited.text
    notice = edited.json()["efatura_link"]
    assert notice["figures_copied"] is False
    assert notice["can_copy"] is True
    listed = client.get("/api/documents", headers=headers).json()
    row = next(item for item in listed["documents"] if item["id"] == photo.id)
    assert row["efatura_link"]["figures_copied"] is False
    assert row["efatura_link"]["can_copy"] is True
