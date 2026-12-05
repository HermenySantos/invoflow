"""Issuer NIF, chosen from seller, buyer and footer blocks.

The expected value is the issuer. Where the extractor on main already returns
that value, a different answer here is a regression.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from app.services.ocr_extract import extract_portuguese_nif
from tests.ocr_extract_baseline import extract_portuguese_nif as main_nif

S, B, V, X = "503504564", "123456789", "509442013", "508887771"
BAD = "503504565"
FOLDER = Path(__file__).parent / "fixtures"

# name, text, expected issuer (None when the only number is the buyer's)
CORPUS = [
    ("nif cliente alone", f"Loja A\nNIF Cliente: {B}\nTotal 1,00", None),
    ("contribuinte cliente alone", f"Loja A\nContribuinte cliente: {B}\nTotal 1,00", None),
    ("seller then nif cliente", f"Loja A\nNIF: {S}\nNIF Cliente: {B}\nTotal 1,00", S),
    ("buyer then seller", f"Loja A\nNIF Cliente: {B}\nNIF: {S}\nTotal 1,00", S),
    ("one line cliente then emitente", f"Loja A\nCliente NIF {B} Emitente NIF {S}\nTotal", S),
    ("one line emitente then cliente", f"Loja A\nEmitente NIF {S} Cliente NIF {B}\nTotal", S),
    ("cliente lda nipc", f"Loja A\nNIF: {S}\nCliente: Empresa Lda\nNIPC {B}\nTotal 1,00", S),
    ("cliente lda contribuinte", f"Loja A\nNIF: {S}\nCliente: Empresa, Lda.\nContribuinte n.º {B}\nTotal 1,00", S),
    ("cliente sa contribuinte", f"Loja A\nNIF: {S}\nCliente: Empresa S.A.\nContribuinte {B}\nTotal 1,00", S),
    ("adquirente unipessoal nipc", f"Loja A\nNIF: {S}\nAdquirente: Empresa Unipessoal Lda\nNIPC {B}\nTotal 1,00", S),
    ("exmo then empresa lda", f"Loja A\nNIF: {S}\nExmo. Sr.\nEmpresa Lda\nContribuinte: {B}\nTotal 1,00", S),
    ("maria nipc", f"Loja A\nNIF: {S}\nCliente: Maria\nNIPC {B}\nTotal 1,00", S),
    ("header nipc then buyer nipc", f"Loja A\nNIPC {S}\nCliente: Empresa Lda\nNIPC {B}\nTotal 1,00", S),
    ("footer nipc after plain nif", f"Loja A\nNIF: {S}\nTotal\nSoftware certificado n.º 1234/AT NIPC {V}", S),
    ("footer contribuinte", f"Loja A\nNIF: {S}\nTotal 1,00\nProcessado por programa certificado n.º 1234/AT\nSoftware Lda NIPC {V}", S),
    ("footer bare after sr frango", f"Sr. Frango\nNIF: {S}\nTotal 1,00\nProcessado por programa certificado 1234/AT\nNIF {V}", S),
    ("footer bare after sra bifana", f"Sra. Bifana\nNIF: {S}\nTotal 1,00\nProcessado por programa certificado 1234/AT\nNIF {V}", S),
    ("contribuinte buyer under cliente, issuer above", f"Loja A\nNIF: {S}\nCliente: Maria\nContribuinte n.º {B}\nTotal 1,00", S),
    ("contribuinte buyer, issuer below", f"Loja A\nCliente: Maria\nContribuinte n.º {B}\nNIF: {S}\nTotal 1,00", S),
    ("buyer first, issuer later", f"Cliente: Maria\nContribuinte {B}\n----\nLoja A\nContribuinte {S}\nTotal", S),
    ("two seller labels, header first", f"Loja A\nContribuinte n.º {S}\nNIF emitente: {X}\nTotal", S),
    ("invalid label then buyer", f"Loja A\nContribuinte n.º {BAD}\nCliente: Maria\nNIF: {B}\nTotal", None),
    ("invalid label then real issuer", f"Loja A\nContribuinte n.º {BAD}\nNIF: {S}\nCliente: Maria\nNIF: {B}\nTotal", S),
    ("only exmo buyer", f"Loja A\nExmo. Sr.\nMaria\nNIF: {B}\nTotal 1,00", None),
    ("only consumidor final", f"Loja A\nCliente: Consumidor final\nNIF: 999999990\nTotal 1,00", None),
    ("contribuinte header only", f"Loja A\nContribuinte n.º {S}\nTotal 1,00", S),
    ("last buyer nif after contribuinte", f"Loja A\nContribuinte n.º {S}\nCliente: Maria\nNIF: {B}", S),
    ("nif emitente then adquirente", f"Loja A\nNIF emitente: {S}\nAdquirente\nMaria\nNIF: {B}", S),
    ("sr joao silva buyer last", f"Loja A\nContribuinte n.º {S}\nSr. João Silva\nNIF: {B}\nTotal 1,00", S),
    ("sr frango then sr joao", f"Sr. Frango\nNIF: {S}\nSr. João Silva\nNIF: {B}\nTotal 1,00", S),
    ("sr frango churrasqueira then joao", f"Sr. Frango Churrasqueira\nNIF: {S}\nSr. João Silva\nNIF: {B}\nTotal 1,00", S),
    ("sr joao single then issuer", f"Loja Azul\nSr. João\nNIF: {B}\nTotal 1,00\nNIF {S}", S),
    ("sr j silva", f"Loja Azul\nSr. J. Silva\nNIF: {B}\nTotal 1,00\nNIF {S}", S),
    ("s bento shop", f"S. Bento Pastelaria\nNIF: {S}\nCliente: Maria\nNIF: {B}\nTotal 1,00", S),
    ("exmo cafe shop", f"Exmo Café\nNIF: {S}\nTotal 1,00", S),
    ("exmo senhor restaurante", f"Exmo Senhor Restaurante\nNIF: {S}\nTotal 1,00", S),
    ("bad checksum then issuer", f"Exmo. Sr.\nNIF: 123456780\nNIF: 123456002", "123456002"),
    ("heading then total then issuer", f"Cliente\nTotal\nNIF: {S}", S),
    ("five filler lines", f"Loja A\nCliente:\nMaria Sousa\nRua das Flores 12\n4000-100 Porto\nTel 912345678\nNIF: {B}\nTotal 1,00\nNIF {S}", S),
    ("para buyer", f"Loja A\nPara: Maria Sousa\nNIF: {B}\nTotal 1,00\nNIF {S}", S),
    ("exrnos", f"Loja A\nExrnos Srs.\nNIF: {B}\nTotal 1,00\nNIF {S}", S),
    ("exm0", f"Loja A\nEXM0 SR\nNIF: {B}\nTotal 1,00\nNIF {S}", S),
    ("nipc is the issuer label", f"Loja A\nNIPC: {S}\nCliente: Maria\nNIF: {B}\nTotal 1,00", S),
]


@pytest.mark.parametrize("name,text,expected", CORPUS, ids=[item[0] for item in CORPUS])
def test_issuer_nif_corpus(name, text, expected):
    assert extract_portuguese_nif(text) == expected, name


def test_followup_keeps_the_cases_main_already_gets_right():
    """Informational on this branch: improvements vs main are allowed."""
    missed = [
        name for name, text, expected in CORPUS
        if main_nif(text) == expected and extract_portuguese_nif(text) != expected
    ]
    assert missed == []


def test_sr_shop_is_not_the_buyer_when_a_person_follows():
    """M1: dropping the earlier-Sr-is-the-shop rule would hide 503504564."""
    text = f"Sr. Frango Churrasqueira\nNIF: {S}\nSr. João Silva\nNIF: {B}"
    assert extract_portuguese_nif(text) == S


def test_one_token_sr_and_an_initial_are_buyer_headings():
    """M2: a Sr. regex that demands two long tokens misses these buyers."""
    assert extract_portuguese_nif(f"Loja Azul\nSr. João\nNIF: {B}\nTotal\nNIF {S}") == S
    assert extract_portuguese_nif(f"Loja Azul\nSr. J. Silva\nNIF: {B}\nTotal\nNIF {S}") == S


def test_invalid_checksum_is_not_the_issuer():
    """M3: a labelled number that fails the check digit is skipped."""
    assert extract_portuguese_nif(f"Loja A\nContribuinte n.º {BAD}\nNIF: {S}\nCliente: Maria\nNIF: {B}") == S
    assert extract_portuguese_nif(f"Loja A\nNIF: {BAD}") is None


def test_a_labelled_nif_beats_a_phone_or_invoice_number():
    phone = "912345675"
    invoice = "100000002"
    assert extract_portuguese_nif(f"Loja A\nTel: {phone}\nNIF: {S}\nTotal 5,00") == S
    assert extract_portuguese_nif(f"Loja A\nFatura n.º {invoice}\nNIF: {S}\nTotal 5,00") == S
    assert extract_portuguese_nif(f"Loja A\nTerminal {invoice}\nNIF {S}\nCliente: Maria\nNIF {B}") == S


def test_buyer_heading_before_both_nifs_keeps_the_issuer():
    assert extract_portuguese_nif(f"Loja A\nCliente: Maria\nNIF {S}\nNIF {B}\nTotal 5,00") == S


def test_buyer_block_without_a_nif_does_not_hide_the_later_issuer():
    assert extract_portuguese_nif(f"Cliente: Maria Sousa\nRua do Sol 1\nLoja A\nNIF: {S}\nTotal 5,00") == S
    assert extract_portuguese_nif(f"Loja A\nConsumidor final\nNIF: 999999990\nTotal 5,00") is None


def test_nipc_outside_a_buyer_block_is_the_issuer():
    """M8: NIPC is a seller label in the header and not inside Cliente."""
    assert extract_portuguese_nif(f"Pastelaria Aurora\nNIPC {S}\nCliente: Empresa Lda\nNIPC {B}") == S


TEXT_DUMPS = {
    "lastnif.png": ("503504564", """Loja Azul

Rua X 1, 4000-100 Porto
Contribuinte n.º 503504564
Fatura simplificada FS 2026/9
Total: 8,00 EUR

Cliente: Maria Sousa

NIF: 123456789
"""),
    "srjoao.png": ("503504564", """Sr. Frango Churrasqueira
Av. Central 1

NIF: 503504564

Sr. João Silva

NIF: 123456789

Total: 9,90 EUR
"""),
    "exmosenhor.png": ("503504564", """Loja Azul Lda

Rua X1

Exmo Senhor

Maria Sousa

NIF: 123456789

Total: 8,00 EUR

NIF emitente 503504564
"""),
    "b2b_nipc.png": ("503504564", """Pastelaria Aurora

NIF: 503504564

Rua das Flores 12, Lisboa
Fatura FT 2026/114
Cliente: Empresa Azul Lda
NIPC 123456789

Total EUR 12,30
"""),
    "footer_sw.png": ("503504564", """Pastelaria Aurora

NIF: 503504564

Rua das Flores 12, Lisboa

Fatura FT 2026/116

Total EUR 12,30

Processado por programa certificado
n.º 1234/AT - Software Exemplo Lda
NIPC 509442013
"""),
}


@pytest.mark.parametrize("name", list(TEXT_DUMPS))
def test_repro_text_dump(name):
    expected, text = TEXT_DUMPS[name]
    assert extract_portuguese_nif(text) == expected


@pytest.mark.ocr_corpus
@pytest.mark.parametrize("name", ["lastnif.png", "srjoao.png", "exmosenhor.png", "b2b_nipc.png", "b2b_contrib.png", "footer_sw.png"])
def test_repro_png_with_tesseract(name):
    tesseract = shutil.which("tesseract")
    if not tesseract:
        pytest.skip("tesseract not installed")
    text = subprocess.check_output([tesseract, str(FOLDER / name), "stdout", "-l", "por"], text=True)
    assert extract_portuguese_nif(text) == "503504564"
