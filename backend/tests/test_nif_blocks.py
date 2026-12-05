"""PR #81 keeps main's issuer-NIF choice.

Each case records the NIF a correct reading would use. The extractor must
return exactly what main returns. Where main is already wrong, the case is
expected to fail until the follow-up branch.
"""

import pytest

from app.services.ocr_extract import extract_portuguese_nif
from tests.ocr_extract_baseline import extract_portuguese_nif as main_nif

S, B, V = "503504564", "123456789", "509442013"
BAD = "503504565"

CORPUS = [
    ("nif cliente alone", f"Loja A\nNIF Cliente: {B}\nTotal 1,00", None),
    ("seller then nif cliente", f"Loja A\nNIF: {S}\nNIF Cliente: {B}\nTotal 1,00", S),
    ("one line cliente then emitente", f"Loja A\nCliente NIF {B} Emitente NIF {S}\nTotal", S),
    ("cliente lda nipc", f"Loja A\nNIF: {S}\nCliente: Empresa Lda\nNIPC {B}\nTotal 1,00", S),
    ("footer nipc after plain nif", f"Loja A\nNIF: {S}\nTotal\nSoftware certificado n.º 1234/AT NIPC {V}", S),
    ("phone before labelled nif", "Loja A\nTel: 912345675\nNIF: 503504564\nTotal 5,00", S),
    ("invoice number before nif", "Loja A\nFatura n.º 100000002\nNIF: 503504564\nTotal 5,00", S),
    ("terminal id before nif", f"Loja A\nTerminal 100000002\nNIF {S}\nCliente: Maria\nNIF {B}\nTotal 5,00", S),
    ("buyer heading then both nifs", f"Loja A\nCliente: Maria\nNIF {S}\nNIF {B}\nTotal 5,00", S),
    ("buyer block without its own nif", f"Cliente: Maria Sousa\nRua do Sol 1\nLoja A\nNIF: {S}\nTotal 5,00", S),
    ("only buyer under cliente", f"Loja A\nCliente: Maria\nNIF: {B}\nTotal 1,00", None),
    ("only consumidor final", f"Loja A\nConsumidor final\nNIF: 999999990\nTotal 1,00", None),
    ("contribuinte header", f"Loja A\nContribuinte n.º {S}\nCliente: Maria\nNIF: {B}", S),
    ("plain header nif", f"Loja A\nNIF: {S}\nTotal 1,00", S),
    ("bad checksum ignored", f"Loja A\nNIF: {BAD}\nNIF: {S}", S),
    ("sr frango shop", f"Sr. Frango\nNIF: {S}\nCliente: Maria\nNIF: {B}\nTotal 1,00", S),
    ("s bento shop", f"S. Bento Pastelaria\nNIF: {S}\nCliente: Maria\nNIF: {B}", S),
    ("exmo buyer then issuer", f"Loja A\nExmo. Sr.\nMaria\nNIF: {B}\nTotal\nNIF {S}", S),
]


@pytest.mark.parametrize("name,text,truth", CORPUS, ids=[item[0] for item in CORPUS])
def test_extractor_matches_main(name, text, truth):
    got = extract_portuguese_nif(text)
    baseline = main_nif(text)
    assert got == baseline, name
    if baseline != truth:
        pytest.xfail(f"main returns {baseline}; the follow-up should return {truth}")
    assert got == truth
