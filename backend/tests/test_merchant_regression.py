"""Merchant lines that must stay at least as good as the first-valid-line rule.

The official OCR corpus does not score the vendor. These cases are the ones a
suffix-or-line-above-the-NIF guess got wrong.
"""

from datetime import date
from decimal import Decimal

from app.services.ocr import OCRResult, _apply_invoice_qr, _merge_fields
from app.services.ocr_extract import ExtractedFields, extract_fields
from app.services.pt_qr import InvoiceQR


def _name(text: str) -> tuple[str | None, bool]:
    fields = extract_fields(text)
    return fields.vendor_name, fields.vendor_low_certainty


def test_name_street_postcode_nif_keeps_the_name():
    layouts = [
        "Padaria Central\nRua Augusta 1\n1100-001 Lisboa\nNIF 123456002",
        "Cafe do Norte\nRua de Santa Catarina 2\nPorto\nNIF 123456002",
        "Loja do Minho\nRua do Souto 3\n4700-000 Braga\nNIF 123456002",
        "Oficina Silva\nTelefone: 213 000 000\nNIF 123456002",
        "Supermercado Bom\nOperador: Ana Sá\nNIF 123456002",
        "Supermercado Bom\nCaixa 2 - Op. Sá\nNIF 123456002",
        "Loja Clara\nPreços c/ IVA inc.\nTotal 2,00",
    ]
    expected = [
        "Padaria Central",
        "Cafe do Norte",
        "Loja do Minho",
        "Oficina Silva",
        "Supermercado Bom",
        "Supermercado Bom",
        "Loja Clara",
    ]
    for text, name in zip(layouts, expected):
        vendor, low = _name(text)
        assert vendor == name, text
        assert low is True


def test_customer_company_and_capital_are_not_the_merchant():
    vendor, low = _name(
        "Fornecedor Real\nCliente: Construções Ferreira Lda\nNIF 123456002"
    )
    assert vendor == "Fornecedor Real"
    assert low is True
    vendor, low = _name("Empresa Exemplo Lda\nCapital Social 5.000 EUR\nNIF 123456002")
    assert vendor == "Empresa Exemplo Lda"
    assert low is False


def test_customer_nif_is_not_the_issuer_nif():
    fields = extract_fields(
        "Mercearia Alves\nCliente: Maria Sousa\nNIF Cliente: 123456789\nNIF: 123456002"
    )
    assert fields.vendor_name == "Mercearia Alves"
    assert fields.vendor_nif == "123456002"


def test_sa_suffix_does_not_match_an_accented_name():
    vendor, low = _name("Ana Sá\nTotal 1,00")
    assert vendor == "Ana Sá"
    assert low is True


def test_disclaimer_then_company_is_the_company():
    fields = extract_fields(
        "TESTE INVOFLOW - NAO E FATURA REAL\nCafe Exemplo Lda\nNIF 999999990"
    )
    assert fields.vendor_name == "Cafe Exemplo Lda"
    assert fields.vendor_low_certainty is False


def test_qr_does_not_treat_a_guessed_merchant_as_certain():
    result = OCRResult(
        vendor_name="1100-001 Lisboa",
        vendor_low_certainty=True,
        confidence=80.0,
        backend="tesseract",
        net_amount=Decimal("8.00"),
    )
    qr = InvoiceQR(
        vendor_nif="123456002",
        document_date=date(2026, 11, 24),
        invoice_number="FT A/1",
        atcud=None,
        net_amount=Decimal("8.00"),
        vat_amount=Decimal("1.84"),
        gross_amount=Decimal("9.84"),
        vat_rate=Decimal("23.00"),
        document_type="FT",
    )
    applied = _apply_invoice_qr(result, qr)
    assert applied.confidence <= 60
    assert applied.needs_review is True


def test_merge_keeps_the_low_certainty_cap():
    base = ExtractedFields(
        vendor_name="Loja do Bairro",
        vendor_low_certainty=True,
        confidence=40.0,
        gross_amount=Decimal("10.00"),
    )
    overlay = ExtractedFields(
        vendor_nif="123456002",
        document_date=date(2026, 11, 24),
        vat_amount=Decimal("2.30"),
        gross_amount=Decimal("10.00"),
    )
    merged = _merge_fields(base, overlay)
    assert merged.vendor_low_certainty is True
    assert merged.confidence <= 60
