"""28 merchant texts. None may come out worse than main's first-line guess."""

from app.services.ocr_extract import extract_fields
from tests.ocr_extract_baseline import _guess_vendor as baseline_vendor

MERCHANTS = [
    "Cliente Feliz Lda\nRua 1\nNIF 123456002",
    "Operador Logístico SA\nZona Industrial\nNIF 123456002",
    "Caixa Geral de Depósitos, S.A.\nAv. João XXI 63\n1100-001 Lisboa\nNIF 123456002",
    "Caixa Agrícola\nRua do Ouro 1\nNIF 123456002",
    "Preço Certo\nTotal 10,00",
    "2000-100 Bar\nRua Nova 1\nNIF 123456002",
    "Teste & Sabor Lda\nRua 1\nNIF 123456002",
    "TESTE INVOFLOW - NAO E FATURA REAL\nCafe Exemplo Lda\nNIF 999999990",
    "Padaria Central\nRua Augusta 1\n1100-001 Lisboa\nNIF 123456002",
    "Cafe do Norte\nPorto\nNIF 123456002",
    "Loja do Minho\n4700-000 Braga\nNIF 123456002",
    "Oficina Silva\nTelefone: 213 000 000\nNIF 123456002",
    "Empresa Exemplo Lda\nCapital Social 5.000 EUR\nNIF 123456002",
    "Supermercado Bom\nOperador: Ana Sá\nNIF 123456002",
    "Supermercado Bom\nCaixa 2 - Op. Sá\nNIF 123456002",
    "Loja Clara\nPreços c/ IVA inc.\nTotal 2,00",
    "Fornecedor Real\nCliente: Construções Ferreira Lda\nNIF 123456002",
    "Ana Sá\nTotal 1,00",
    "PROMOCAO DE NATAL\nPadaria Exemplo S.A.\nNIF 123456002",
    "CONTINENTE MODELO\nNIF 123456002",
    "CONTOSO LTD.\nTotal 10,00",
    "Padaria Exemplo Lda\nNIF 123456002",
    "Restaurante O Pátio\nRua 2\nNIF 123456002",
    "Farmácia Central\nAv. da Liberdade 1\nNIF 123456002",
    "EDP Comercial\nNIF 123456002",
    "Worten\nLisboa\nNIF 123456002",
    "Exmo Café\nRua 4\nNIF 123456002",
    "Mercearia Alves\nCliente: Maria Sousa\nNIF: 123456002",
]


def test_twenty_eight_merchants_match_main_or_skip_only_the_banner():
    assert len(MERCHANTS) == 28
    for text in MERCHANTS:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        main_name = baseline_vendor(lines)
        ours = extract_fields(text).vendor_name
        if ours == main_name:
            continue
        assert "FATURA" in (main_name or "").upper(), (main_name, ours, text)
        assert ours == "Cafe Exemplo Lda"