"""PR #81 keeps main's issuer-NIF choice.

Each case records the NIF a correct reading would use. The extractor must
return exactly what main returns, on the corpus and on the held-out layouts.
Where main is already wrong, the case is expected to fail until the follow-up.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from app.services.ocr_extract import extract_portuguese_nif
from tests.ocr_extract_baseline import extract_portuguese_nif as main_nif

S, B, V, X = "503504564", "123456789", "509442013", "508887771"
BAD = "503504565"
FC = "999999990"
FOLDER = Path(__file__).parent / "fixtures"


def _valid(n8: str) -> str:
    total = sum(int(digit) * (9 - i) for i, digit in enumerate(n8))
    check = 11 - total % 11
    return n8 + ("0" if check >= 10 else str(check))


PH = _valid("91234567")
PH2 = _valid("21300000")
INV = _valid("10000000")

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
    ("bad checksum then issuer", "Exmo. Sr.\nNIF: 123456780\nNIF: 123456002", "123456002"),
    ("heading then total then issuer", f"Cliente\nTotal\nNIF: {S}", S),
    ("five filler lines", f"Loja A\nCliente:\nMaria Sousa\nRua das Flores 12\n4000-100 Porto\nTel 912345678\nNIF: {B}\nTotal 1,00\nNIF {S}", S),
    ("para buyer", f"Loja A\nPara: Maria Sousa\nNIF: {B}\nTotal 1,00\nNIF {S}", S),
    ("exrnos", f"Loja A\nExrnos Srs.\nNIF: {B}\nTotal 1,00\nNIF {S}", S),
    ("exm0", f"Loja A\nEXM0 SR\nNIF: {B}\nTotal 1,00\nNIF {S}", S),
    ("nipc is the issuer label", f"Loja A\nNIPC: {S}\nCliente: Maria\nNIF: {B}\nTotal 1,00", S),
    ("45 invoice number alone", "Loja A\nFatura 450000001\nTotal 1", None),
    ("45 invoice number before the issuer", f"Loja A\nFatura 450000001\n{S}", S),
    ("45 buyer nif", f"Exmo. Sr.\nMaria\nNIF 451234561\nLoja A\nNIF {S}", S),
    ("45 value on a QR A field", f"Loja A\nA:451234561*B:{S}", S),
    ("40 prefix is not a nif", f"Loja A\n{_valid('40000000')}\nTotal 1", None),
    ("41 prefix is not a nif", f"Loja A\n{_valid('41000000')}\nTotal 1", None),
    ("seller after a slash is not the buyer", f"Cliente NIF {B} / NIF {S}", S),
    ("seller after a pipe is not the buyer", f"Cliente NIF {B} | NIF {S}", S),
    ("seller after a semicolon is not the buyer", f"Cliente NIF {B} ; NIF {S}", S),
    ("contribuinte label beats an earlier bare number", f"Loja A\n{B}\nContribuinte: {S}\nTotal 1,00", S),
    ("bare nif keeps a PT prefix", f"Loja A\nPT{S}\nTotal 1,00", S),
]

# The 61 layouts from the 3439493 held-out set.
HELD_OUT = [
    ("buyer block, no blank line, totals right after", f"Loja A\nNIF: {S}\nCliente: Maria\nNIF: {B}\nTotal 5,00", S),
    ("buyer block without NIF, issuer block after it", f"Cliente: Maria Sousa\nRua do Sol 1\nLoja A\nNIF: {S}\nTotal 5,00", S),
    ("seller header after buyer block with NIF", f"Cliente: Maria\nNIF: {B}\nLoja A\nNIF: {S}\nTotal 5,00", S),
    ("buyer heading, address lines, then Emitente label", f"Cliente: Maria\nRua do Sol 1\n1100-001 Lisboa\nEmitente: Loja A\nNIF: {S}\nTotal 5,00", S),
    ("two-column flattened: names then NIFs", f"Loja A            Cliente: Maria\nNIF {S}           NIF {B}\nRua 1             Rua 2\nTotal 5,00", S),
    ("two-column flattened: NIF on heading line", f"NIF {S}   Cliente: Maria Sousa\nNIF {B}\nTotal 5,00", S),
    ("two-column: Cliente/Emitente headings then Contribuinte numbers", f"Cliente          Emitente\nContribuinte {B}    Contribuinte {S}\nTotal 5,00", S),
    ("two-column: Emitente/Cliente headings then NIFs", f"Emitente          Cliente\nNIF {S}    NIF {B}\nTotal 5,00", S),
    ("buyer block 4 lines below heading", f"Loja A\nNIF: {S}\nCliente:\nMaria Sousa\nRua do Sol 1\n1100-001 Lisboa\nNIF: {B}\nTotal 5,00", S),
    ("buyer heading directly after issuer name, NIF both below", f"Loja A\nCliente: Maria\nNIF {S}\nNIF {B}\nTotal 5,00", S),
    ("Dados do cliente", f"Loja A\nNIF: {S}\nDados do cliente\nMaria Sousa\nNIF: {B}\nTotal 5,00", S),
    ("Dados do cliente BEFORE issuer", f"Dados do cliente\nMaria Sousa\nNIF: {B}\nLoja A\nNIF: {S}\nTotal 5,00", S),
    ("Factura a: before issuer", f"Factura a:\nMaria Sousa\nNIF {B}\nLoja A\nNIF {S}\nTotal 5,00", S),
    ("Factura a: after issuer", f"Loja A\nNIF {S}\nFactura a:\nMaria Sousa\nNIF {B}\nTotal 5,00", S),
    ("Destinatário before issuer", f"Destinatário\nMaria Sousa\nNIF {B}\nLoja A\nNIF {S}\nTotal 5,00", S),
    ("Consumidor final 999999990 after issuer", f"Loja A\nNIF: {S}\nConsumidor final\nNIF: {FC}\nTotal 5,00", S),
    ("NIF: 999999990 bare at top, issuer later", f"NIF: {FC}\nLoja A\nNIF: {S}\nTotal 5,00", S),
    ("only Consumidor final NIF, no issuer NIF", f"Loja A\nConsumidor final\nNIF {FC}\nTotal 5,00", None),
    ("only NIF: 999999990 unlabelled-buyer", f"Loja A\nNIF: {FC}\nTotal 5,00", None),
    ("no labels at all: issuer first", f"Loja A\n{S}\nMaria Sousa\n{B}\nTotal 5,00", S),
    ("no labels at all: buyer first", f"Maria Sousa\n{B}\nLoja A\n{S}\nTotal 5,00", S),
    ("Cliente Feliz Lda issuer, NIF same line", f"Cliente Feliz Lda  NIF {S}\nRua 1\nTotal 5,00", S),
    ("Consumidor Eletronica Lda issuer, NIF same line", f"Consumidor Eletronica Lda NIF {S}\nTotal 5,00", S),
    ("Adquirente Seguros SA issuer, NIF line below", f"Adquirente Seguros, SA\nNIF {S}\nCliente: Maria\nNIF {B}\nTotal 5,00", S),
    ("certificate line at top, issuer then buyer", f"Processado por programa certificado n.º 1234/AT\nLoja A\nNIF {S}\nCliente: Maria\nNIF {B}\nTotal 5,00", S),
    ("certificate line at top, buyer BEFORE issuer", f"Processado por programa certificado n.º 1234/AT\nCliente: Maria\nNIF {B}\nLoja A\nNIF {S}\nTotal 5,00", S),
    ("ATCUD line at top", f"ATCUD: ABCD1234-5\nLoja A\nNIF {S}\nCliente: Maria\nNIF {B}\nTotal 5,00", S),
    ("ATCUD at top, Exmo. Sr. buyer after issuer", f"ATCUD: ABCD1234-5\nLoja A\nNIF {S}\nExmo. Sr.\nMaria\nNIF {B}\nTotal 5,00", S),
    ("issuer NIF only in footer, buyer NIF in header", f"Cliente: Maria\nNIF: {B}\nItem 1   5,00\nTotal 5,00\nLoja A Lda - NIF {S}", S),
    ("issuer NIF only in footer, unlabelled buyer NIF in header", f"Maria Sousa\nNIF {B}\nItem 1   5,00\nTotal 5,00\nLoja A Lda - NIF {S}", S),
    ("issuer in footer + software NIF later in footer", f"Item 1   5,00\nTotal 5,00\nLoja A Lda - NIF {S}\nProcessado por programa certificado n.º 1234/AT\nSoftware Lda NIF {V}", S),
    ("shop named Total (fuel), buyer after issuer", f"TOTAL ENERGIES\nNIF {S}\nCliente: Maria\nNIF {B}\nTotal 5,00", S),
    ("shop named Total Fitness Lda, buyer then totals", f"Total Fitness Lda\nNIF {S}\nCliente: Maria\nNIF {B}\nTotal 5,00", S),
    ("Contribuinte for both, buyer under Exmo. Sr.", f"Loja A\nContribuinte {S}\nExmo. Sr.\nMaria\nContribuinte {B}\nTotal 5,00", S),
    ("NIPC for both, Lda buyer", f"Loja A Lda\nNIPC {S}\nCliente: Empresa Azul Lda\nNIPC {B}\nTotal 5,00", S),
    ("Contribuinte for both, no buyer heading, adquirente word", f"Loja A\nContribuinte n.º {S}\nContribuinte do adquirente n.º {B}\nTotal 5,00", S),
    ("Contribuinte for both, no headings at all", f"Loja A\nContribuinte n.º {S}\nMaria Sousa\nContribuinte n.º {B}\nTotal 5,00", S),
    ("NIPC for both, buyer first with Cliente heading", f"Cliente: Empresa Azul Lda\nNIPC {B}\nLoja A Lda\nNIPC {S}\nTotal 5,00", S),
    ("valid-checksum phone before labelled NIF", f"Loja A\nTel: {PH}\nNIF: {S}\nTotal 5,00", S),
    ("valid-checksum landline before labelled NIF", f"Loja A\nTel {PH2[:3]} {PH2[3:6]} {PH2[6:]}\nContribuinte {S}\nTotal 5,00", S),
    ("valid-checksum invoice number before NIF", f"Loja A\nFatura n.º {INV}\nNIF: {S}\nTotal 5,00", S),
    ("valid-checksum terminal id before NIF", f"Loja A\nTerminal {INV}\nNIF {S}\nCliente: Maria\nNIF {B}\nTotal 5,00", S),
    ("phone inside buyer block", f"Loja A\nNIF {S}\nCliente: Maria\nTel {PH}\nNIF {B}\nTotal 5,00", S),
    ("AT QR text line with both NIFs, no other NIF", f"Loja A\nA:{S}*B:{B}*C:PT*D:FT*E:N*F:20261205\nTotal 5,00", S),
    ("QR text line B-first order", f"Loja A\nB:{B}*A:{S}*C:PT*D:FT\nTotal 5,00", S),
    ("credit note referencing another invoice's NIF", f"NOTA DE CRÉDITO NC 2026/3\nLoja A\nNIF {S}\nRef. fatura FT 2026/10 emitida por Outra Lda NIF {X}\nTotal -5,00", S),
    ("credit note, reference line first", f"Ref. fatura FT 2026/10 emitida por Outra Lda NIF {X}\nNOTA DE CRÉDITO NC 2026/3\nLoja A\nNIF {S}\nTotal -5,00", S),
    ("lowercase", f"loja a\nnif {S}\ncliente: maria\nnif {B}\ntotal 5,00", S),
    ("UPPERCASE", f"LOJA A\nNIF {S}\nCLIENTE: MARIA\nNIF {B}\nTOTAL 5,00", S),
    ("Cllente slip", f"Loja A\nNIF {S}\nCllente: Maria\nNIF {B}\nTotal 5,00", S),
    ("Exmo Sr accent-stripped, before issuer", f"Exmo Sr\nMaria\nNIF {B}\nLoja A\nNIF {S}\nTotal 5,00", S),
    ("Contribulnte slip", f"Loja A\nContribulnte {S}\nCliente: Maria\nContribulnte {B}\nTotal 5,00", S),
    ("NIF split by spaces", f"Loja A\nNIF 503 504 564\nCliente: Maria\nNIF 123 456 789\nTotal 5,00", S),
    ("Spanish CIF issuer, PT buyer NIF", f"Tienda Sol S.L.\nCIF B12345674\nCliente: Maria\nNIF cliente {B}\nTotal 5,00", None),
    ("Spanish NIF-IVA issuer, PT buyer without heading", f"Tienda Sol S.L.\nNIF-IVA ES B12345674\nNIF {B}\nTotal 5,00", None),
    ("Spanish CIF issuer, PT NIF in footer as buyer", f"Tienda Sol S.L.\nCIF B12345674\nTotal 5,00\nNIF cliente {B}", None),
    ("PT issuer + Spanish buyer CIF", f"Loja A\nNIF {S}\nCliente: Tienda Sol S.L.\nCIF B12345674\nTotal 5,00", S),
    ("two pages, repeated header and buyer", f"Loja A\nNIF {S}\nCliente: Maria\nNIF {B}\nItem 1   5,00\nItem 2   3,00\nTotal 8,00\nPágina 1/2\n\nLoja A\nNIF {S}\nCliente: Maria\nNIF {B}\nItem 3   2,00\nTotal 10,00\nPágina 2/2", S),
    ("page 2 starts with buyer block", f"Loja A\nNIF {S}\nItem 1   5,00\nTotal 5,00\nPágina 1/2\n\nCliente: Maria\nNIF {B}\nItem 2   3,00\nTotal 8,00\nPágina 2/2", S),
    ("two receipts stapled, second issuer different", f"Loja A\nNIF {S}\nCliente: Maria\nNIF {B}\nTotal 5,00\n\nLoja B\nNIF {X}\nTotal 7,00", S),
    ("30 item lines between heading and buyer NIF", f"Loja A\nNIF {S}\nCliente: Maria\n" + "\n".join(f"Item {i}  1,00" for i in range(30)) + f"\nNIF {B}\nTotal 30,00", S),
]

CASES = [("corpus", *item) for item in CORPUS] + [("held-out", *item) for item in HELD_OUT]
FOLLOW_UP = "main returns the wrong issuer NIF; the follow-up is cursor/issuer-nif-blocks"


def _main_misses(text: str, truth: str | None) -> bool:
    return main_nif(text) != truth


@pytest.mark.parametrize("source,name,text,truth", CASES, ids=[f"{source}: {name}" for source, name, _text, _truth in CASES])
def test_extractor_matches_main(source, name, text, truth):
    assert extract_portuguese_nif(text) == main_nif(text), f"{source} {name}"


@pytest.mark.xfail(strict=True, reason=FOLLOW_UP)
@pytest.mark.parametrize(
    "source,name,text,truth",
    [item for item in CASES if _main_misses(item[2], item[3])],
    ids=[f"{source}: {name}" for source, name, text, truth in CASES if _main_misses(text, truth)],
)
def test_main_misses_this_issuer(source, name, text, truth):
    assert extract_portuguese_nif(text) == truth, f"{source} {name}"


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
def test_repro_text_dump_matches_main(name):
    _truth, text = TEXT_DUMPS[name]
    assert extract_portuguese_nif(text) == main_nif(text), name


@pytest.mark.xfail(strict=True, reason=FOLLOW_UP)
@pytest.mark.parametrize(
    "name",
    [name for name, (truth, text) in TEXT_DUMPS.items() if main_nif(text) != truth],
)
def test_main_misses_this_text_dump(name):
    truth, text = TEXT_DUMPS[name]
    assert extract_portuguese_nif(text) == truth, name


PNGS = ["lastnif.png", "srjoao.png", "exmosenhor.png", "b2b_nipc.png", "b2b_contrib.png", "footer_sw.png"]


def _png_text(name: str) -> str | None:
    tesseract = shutil.which("tesseract")
    if not tesseract or not (FOLDER / name).exists():
        return None
    return subprocess.check_output([tesseract, str(FOLDER / name), "stdout", "-l", "por"], text=True)


_PNG_TEXT = {name: _png_text(name) for name in PNGS}


@pytest.mark.ocr_corpus
@pytest.mark.parametrize("name", PNGS)
def test_repro_png_matches_main(name):
    text = _PNG_TEXT[name]
    if text is None:
        pytest.skip("tesseract not installed")
    assert extract_portuguese_nif(text) == main_nif(text), name


@pytest.mark.ocr_corpus
@pytest.mark.xfail(strict=True, reason=FOLLOW_UP)
@pytest.mark.parametrize(
    "name",
    [name for name, text in _PNG_TEXT.items() if text is not None and main_nif(text) != "503504564"],
)
def test_main_misses_this_png(name):
    text = _PNG_TEXT[name]
    assert text is not None
    assert extract_portuguese_nif(text) == "503504564", name
