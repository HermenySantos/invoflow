"""
Portuguese receipt/invoice field extraction from OCR text.

Adapted as ideas (not copied code) from the TaxHacker OSS pipeline:
OCR/text first, then a structured schema (vendor, tax id, date, amounts).
This module is regex/heuristic only — no paid APIs.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Optional


# Standard / intermediate / reduced rates, then exempt.
PT_VAT_RATES = tuple(
    Decimal(rate)
    for rate in (
        "23.00", "13.00", "6.00",   # Mainland
        "22.00", "12.00", "5.00",   # Madeira
        "16.00", "9.00", "4.00",    # Azores
        "0.00",
    )
)

NIF_LABELED = re.compile(
    r"(?:NIF|NIPC|N\.?\s*I\.?\s*F\.?|Contribuinte|N\.?\s*Contribuinte)"
    r"[:\s]*([PT]{0,2}\s*\d{9})",
    re.IGNORECASE,
)
CUSTOMER_LABEL = re.compile(r"cliente|adquirente|consumidor|customer", re.IGNORECASE)
# A section heading, not "Contribuinte 500829993" (that line is the issuer)
# and not a brand such as "Exmo Café".
_BUYER_HEADER = re.compile(
    r"(?i)^(?:dados do cliente|caro cliente)\b\s*$"
    r"|^(?:cliente|adquirente|consumidor|customer)\s*:"
    r"|^(?:cliente|adquirente|consumidor|customer)\s*$"
    r"|^para\s*:"
    r"|^(?:factura|fatura)\s+a\s*:"
    r"|^destinat[aá]rio\b"
    r"|^consumidor\s+final\b"
    r"|^nif do cliente\b"
    r"|^contribuinte cliente\b"
    r"|^contribuinte\s*$"
    r"|^exm[oa]s?(?:\s+(?:srs?|sras?|senhor(?:es)?|senhoras?|clientes?))?(?:\s+\S+){0,4}\s*$"
    r"|^(?:sr|sra)\s+[A-ZÁÉÍÓÚÀÂÊÔÃÕÇ][\w'’.-]*"
)
_BUYER_FOOTER = re.compile(r"(?i)obrigad|bem[\s-]?vind")
_BUYER_WINDOW = 4
_SELLER_HEADER = re.compile(r"(?i)^(?:fornecedor|emitente|vendedor)\b")
_SELLER_WORD = re.compile(r"(?i)\b(?:fornecedor|emitente|vendedor)\b")
NIF_BARE = re.compile(r"\b(?:PT)?(\d{9})\b")
DATE_DMY = re.compile(
    r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})\b"
)
DATE_YMD = re.compile(
    r"\b(\d{4})[./-](\d{1,2})[./-](\d{1,2})\b"
)
DATE_PT_TEXT = re.compile(
    r"\b(\d{1,2})\s+de\s+([A-Za-zÀ-ÿ]{3,})\.?\s+de\s+(\d{4})\b",
    re.IGNORECASE,
)
DATE_PT_ABBR = re.compile(
    r"\b(\d{1,2})[./-]([A-Za-zÀ-ÿ]{3,})\.?[./-](\d{4})\b",
    re.IGNORECASE,
)
_ISSUE_LABEL = re.compile(
    r"data\s+de\s+emiss[aã]o|data\s+do\s+documento|issue\s+date|invoice\s+date|"
    r"(?<![A-Za-zÀ-ÿ])(?:data|date)\b",
    re.IGNORECASE,
)
_DUE_LABEL = re.compile(
    r"\bvencimento\b|\bdue(?:\s+date)?\b|\bdata\s+limite\b|\bpagamento\s+at[eé]\b",
    re.IGNORECASE,
)
_LETTERHEAD = re.compile(
    r"^[A-ZÀ-Ý][\wÀ-ÿ.'’\- ]{1,40},\s*\d{1,2}\s+de\s+",
)
# A heading. Citation and origin lines are not the document's own title.
_TITLE_HEAD = re.compile(
    r"^\s*(?:fatura|factura|nota\s+de|notade|n0ta|credit\s+note|invoice|recibo)\b",
    re.IGNORECASE,
)
_NUMBER_HEAD = re.compile(r"^\s*(?:FT|FR|FS|NC|ND)\b", re.IGNORECASE)
_ORIGIN_LINE = re.compile(
    r"^\s*(?:fatura\s+de\s+origem|ref\.|referente\b|doc\.?\s*origem)",
    re.IGNORECASE,
)
_NOTA_TITLE = re.compile(
    r"^\s*nota\s+de\s+(?:cr[eé]dito|d[eé]bito)\b",
    re.IGNORECASE,
)
# A credit or debit heading, including the OCR slips the gate listed.
_NC_HEAD = re.compile(
    r"^\s*(?:n[o0]ta\s*de\s*cr[eé]d(?:ito|lto|1to)|notade\s+cr[eé]dito|credit\s+note)\b",
    re.IGNORECASE,
)
_ND_HEAD = re.compile(
    r"^\s*(?:n[o0]ta\s*de\s*d[eé]bito|notade\s+d[eé]bito|debit\s+note)\b",
    re.IGNORECASE,
)
# "será emitida" is a promise of a later note, not this document's title.
_FUTURE_MENTION = re.compile(r"\bemitid", re.IGNORECASE)
_CREDIT_DEBIT_SIGNAL = re.compile(
    r"n[o0]ta\s*de\s*cr[eé]d(?:ito|lto|1to)|"
    r"n[o0]ta\s*cr[eé]dito|"
    r"n[o0]ta\s+cr\.|"
    r"n[o0]ta\s*de\s*d[eé]bito|"
    r"notade\s+cr[eé]dito|"
    r"notade\s+d[eé]bito|"
    r"credit\s+note|"
    r"credit\s+memo|"
    r"debit\s+note|"
    r"\bcr[eé]dlto\b|"
    r"a\s+creditar|"
    r"a\s+debitar|"
    r"retificativ[oa]|"
    r"rectificativ[oa]|"
    r"\bestorno\b|"
    r"\bdevolu[cç][aã]o\b|"
    r"\brefund\b|"
    r"documento\s+de\s+cr[eé]dito|"
    r"cr[eé]dito\s+a\s+favor|"
    r"(?<![A-Za-z0-9])n\s*/\s*[^\w\s]{0,2}\s*c(?![A-Za-z0-9])|"
    r"(?<![A-Za-z0-9])nc-[A-Za-z0-9]|"
    r"(?<![A-Za-z0-9])nca/|"
    r"anula",
    re.IGNORECASE,
)
# "NC/A/5", "NC A/5", "NC 2026A5", "Nº: NC 5". A quantity such as "NC 3m" is not one.
_NC_SERIES = re.compile(
    r"(?<![A-Za-z])(?P<series>NC|ND)\s*[/: ]\s*(?P<number>[A-Z0-9][A-Z0-9/.\-]{0,30})",
    re.IGNORECASE,
)
_REF_PAREN = re.compile(r"\([^)]*\bref\.?[^)]*\)", re.IGNORECASE)
# "ref FT B/99" without parentheses. Stops before "n.º FT A/12".
_INLINE_REF = re.compile(
    r"\bref\.?\s+(?:FT|FR|FS|NC|ND)\b(?:\s*/?\s*[A-Z0-9][A-Z0-9/.\-]{0,30})?",
    re.IGNORECASE,
)
_PURCHASE_LINE = re.compile(
    r"^\s*(?:fatura|factura|invoice|recibo)\b",
    re.IGNORECASE,
)
_NUMBER_INTRO = re.compile(r"n[º°.]|n[úu]mero\s*$", re.IGNORECASE)
DISCOUNT = re.compile(r"\b(?:desconto|discount|abatimento)\b", re.IGNORECASE)
# Series codes stay on the number ("FT A/12"). Words such as Invoice do not.
_SERIES_CODES = {"FT", "FR", "FS", "NC", "ND"}
INVOICE_NO = re.compile(
    r"(?<![A-Za-z])(?P<series>FT|FR|FS|NC|ND|Fatura|Factura|Recibo|Invoice)"
    r"[:\s#º°]+(?=\S*\d)(?P<number>[A-Z0-9][A-Z0-9/.\-]{1,30})",
    re.IGNORECASE,
)
# A hyphen glued to a label ("Total-12,30", "IVA 23%-2,30") is not a minus.
# A minus is a sign when whitespace (or the start of the line) precedes it.
MONEY = re.compile(
    r"(?<![\d.,])(?P<open>\()?(?P<prefix>[-−])?"
    r"(?P<amount>\d{1,3}(?:[.\s]\d{3})*(?:,\s*\d{2})|\d+,\s*\d{2}|\d+\.\d{2})"
    r"(?P<suffix>[-−])?(?P<close>\))?(?!\d)"
)
_PT_MONTHS = {
    "janeiro": 1, "jan": 1,
    "fevereiro": 2, "fev": 2,
    "marco": 3, "mar": 3,
    "abril": 4, "abr": 4,
    "maio": 5, "mai": 5,
    "junho": 6, "jun": 6,
    "julho": 7, "jul": 7,
    "agosto": 8, "ago": 8,
    "setembro": 9, "set": 9,
    "outubro": 10, "out": 10,
    "novembro": 11, "nov": 11,
    "dezembro": 12, "dez": 12,
}
DATE_BROKEN_YEAR = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{2})\s+(\d{2})(?!\d|:)")
VAT_LABEL = re.compile(
    r"\b(?:IVA|I\.V\.A\.|VAT|MwSt\.?|Sales\s+tax|Imposta)\b",
    re.IGNORECASE,
)
VAT_SKIP = re.compile(r"senkung|reduction", re.IGNORECASE)
RATE_IN_LINE = re.compile(r"\b(\d{1,2})(?:[.,]\d+)?\s*%")
SKIP_TOTAL_LINE = re.compile(
    r"r[uüú]ckgeld|troco|previous\s+balance|total\s+due|amount\s+due|"
    r"\bbar\b|numer[aá]rio|subtotal|senkung",
    re.IGNORECASE,
)
STRONG_TOTAL = re.compile(
    r"\b(?:total(?:e)?|summe|somma|valor\s+total)\b",
    re.IGNORECASE,
)
PAYMENT_TOTAL = re.compile(
    r"\b(?:importo\s+pagato|pagamento|to\s*pay)\b",
    re.IGNORECASE,
)
NET_LINE = re.compile(
    r"(?:Incid[eê]ncia|Base|Net(?:o)?|Il[ií]quido|Taxable)[:\s]*(?:EUR|€)?\s*"
    r"(\d{1,3}(?:[.\s]\d{3})*,\d{2}|\d+[.,]\d{2})",
    re.IGNORECASE,
)
SKIP_VENDOR = re.compile(
    r"^(nif|nipc|contribuinte|fatura|factura|recibo|total|iva|data|tel|www|"
    r"http|email|rua|av\.|avenida|pt-|portugal)\b",
    re.IGNORECASE,
)
# Test banners and disclaimers are not the merchant, even when they are the first line.
_DISCLAIMER_LINE = re.compile(
    r"(?i)(?:\bteste\b|n[aã]o\s+[eé]\s+(?:uma?\s+)?(?:fatura|factura|recibo)|"
    r"\bdisclaimer\b|fict[ií]ci|sem\s+valor|documento\s+de\s+teste|n[aã]o\s+[eé]\s+real)"
)
# Case-sensitive whole words. These mark a chosen line as certain. They never
# override the first valid line.
_COMPANY_SUFFIX = re.compile(
    r"(?<![\wÀ-ÿ])(?:Lda\.|Lda|S\.A\.|Unipessoal|SA)(?![\wÀ-ÿ])"
)
# A postcode, a city on its own, a phone, capital, an operator, the customer
# or a price line is not the merchant.
_NOT_MERCHANT = re.compile(
    r"(?i)^(?:telefone\b|tel\b|tlm\b|capital\s+social\b|operador\b|caixa\b|"
    r"cliente\b|adquirente\b|pre[cç]os?\b)"
)
_POSTCODE_LINE = re.compile(r"^\d{4}-\d{3}\b")
_CITY_ONLY = re.compile(
    r"(?i)^(?:lisboa|porto|braga|coimbra|faro|aveiro|set[uú]bal|leiria|viseu|"
    r"guarda|beja|[eé]vora)\.?$"
)


@dataclass
class ExtractedFields:
    vendor_name: Optional[str] = None
    # True when the name is only the first plausible line, with no company
    # suffix and no NIF beside it. Confidence is capped in that case.
    vendor_low_certainty: bool = False
    vendor_nif: Optional[str] = None
    invoice_number: Optional[str] = None
    document_date: Optional[date] = None
    net_amount: Optional[Decimal] = None
    vat_amount: Optional[Decimal] = None
    gross_amount: Optional[Decimal] = None
    vat_rate: Optional[Decimal] = None
    # Confirmed type. OCR never sets this; only an AT QR of FT/FS/FR/NC/ND does.
    document_type: Optional[str] = None
    # Prefill only. Netting and confirmation ignore both.
    suggested_type: Optional[str] = None
    suggested_invoice_number: Optional[str] = None
    # One entry per VAT rate when the receipt has more than one; rate is then None.
    vat_breakdown: Optional[list[dict]] = None
    confidence: float = 0.0
    needs_review: bool = True

    def to_raw_dict(self) -> dict:
        data = asdict(self)
        for key in ("net_amount", "vat_amount", "gross_amount", "vat_rate"):
            if data[key] is not None:
                data[key] = str(data[key])
        if data["document_date"] is not None:
            data["document_date"] = data["document_date"].isoformat()
        return data


def parse_pt_amount(raw: str) -> Optional[Decimal]:
    """Parse a PT/EU money string, including a trailing minus and parentheses."""
    if not raw:
        return None
    cleaned = raw.strip().replace(" ", "").replace("€", "").replace("EUR", "")
    sign = 1
    if cleaned.startswith("(") and cleaned.endswith(")"):
        sign = -1
        cleaned = cleaned[1:-1]
    if cleaned.endswith("-") or cleaned.endswith("−"):
        sign = -1
        cleaned = cleaned[:-1]
    if cleaned[:1] in "+-−":
        if cleaned[0] in "-−":
            sign = -1
        cleaned = cleaned[1:]
    cleaned = _normalise_separators(cleaned)
    try:
        value = Decimal(cleaned) * sign
    except InvalidOperation:
        return None
    if abs(value) > Decimal("1000000"):
        return None
    return value.quantize(Decimal("0.01"))


def _normalise_separators(number: str) -> str:
    """Make the decimal separator a dot and drop thousands separators.

    The last separator is the decimal one, unless exactly three digits follow
    it (1.234 / 1,234), which is a thousands group.
    """
    last = max(number.rfind("."), number.rfind(","))
    if last == -1:
        return number
    decimals = number[last + 1 :]
    integer = number[:last].replace(".", "").replace(",", "")
    if len(decimals) == 3:
        return integer + decimals
    return f"{integer}.{decimals}"


_FOOTER_LINE = re.compile(
    r"(?i)processado por|programa certificado|software certificado|emitido por programa|\batcud\b"
)
_TOTAL_LINE = re.compile(r"(?i)^\s*total\b")
_SELLER_SECTION = re.compile(r"(?i)^\s*(?:fornecedor|emitente|vendedor)\b")
_NIF_LABEL = re.compile(r"(?i)\b(?:nif|nipc|contribuinte)\b")
_GENERIC_CONSUMER_NIF = "999999990"


def extract_portuguese_nif(text: str) -> Optional[str]:
    """Issuer NIF from one pass over blocks. A buyer-block NIF is never returned."""
    if not text:
        return None
    hits = _nif_hits(text)
    labelled = [hit for hit in hits if hit[0] == "seller" and hit[2]]
    if labelled:
        return labelled[0][1]
    header = [hit for hit in hits if hit[0] == "seller"]
    if header:
        return header[0][1]
    footer = [hit for hit in hits if hit[0] == "footer" and hit[2]]
    if footer:
        return footer[0][1]
    footer = [hit for hit in hits if hit[0] == "footer"]
    if footer:
        return footer[0][1]
    return None


def _normalise_buyer_line(line: str) -> str:
    """One form for the salutation spellings, including common OCR slips."""
    text = re.sub(r"(?i)\((?:s|a|os|as)\)", "", line)
    text = re.sub(r"(?i)(?<=exm)a?\.?\s*[º°]", "o", text)
    text = re.sub(r"(?i)(?<=exm)a\.?\s*ª", "a", text)
    text = text.replace("º", "o").replace("ª", "a").replace("°", "o")
    text = re.sub(r"(?i)exrnos", "exmos", text)
    text = re.sub(r"(?i)exrno", "exmo", text)
    text = re.sub(r"(?i)exm0", "exmo", text)
    text = re.sub(r"(?i)cl[1í]ente", "cliente", text)
    text = re.sub(r"(?i)excelent[ií]ssim[oa]s?", "exmo", text)
    text = re.sub(r"(?i)\bex\s*\.\s*m([oa]s?)\b", r"exm\1", text)
    text = re.sub(r"(?i)\bexm\s*\.\s*([oa]s?)\b", r"exm\1", text)
    text = text.replace(".", " ")
    return re.sub(r"\s+", " ", text).strip()


def _is_buyer_header_line(line: str) -> bool:
    if not line or _BUYER_FOOTER.search(line):
        return False
    normalised_prefix = _normalise_buyer_line(line)
    explicit = bool(re.match(r"(?i)^(?:cliente|adquirente|consumidor|customer|para|exm)", normalised_prefix))
    if _COMPANY_SUFFIX.search(line) and not explicit:
        return False
    normalised = _normalise_buyer_line(line)
    if not _BUYER_HEADER.match(normalised):
        return False
    # "Exmo Café" is a shop. A salutation continues with Sr, Senhor or a person.
    if re.match(r"(?i)^exm[oa]", normalised) and not re.match(
        r"(?i)^exm[oa]s?(?:\s+(?:srs?|sras?|senhor(?:es)?|senhoras?|clientes?|drs?|dras?))?\s*$"
        r"|^(?:exm[oa]s?\s+(?:srs?|sras?)\b)",
        normalised,
    ):
        return False
    return True


def _sr_tokens(line: str) -> list[str]:
    """Name tokens after Sr. or Sra. Empty when the line is not that title."""
    match = re.match(r"(?i)^(sr|sra)\s+(.+)$", _normalise_buyer_line(line))
    if not match:
        return []
    return [token for token in match.group(2).split() if token]


def _non_footer_indexes(lines: list[str]) -> set[int]:
    """Lines before the totals or the software-certification footer."""
    keep: set[int] = set()
    for index, line in enumerate(lines):
        if _FOOTER_LINE.search(line) or _TOTAL_LINE.match(line.strip()):
            break
        keep.add(index)
    return keep


def _buyer_start_indexes(lines: list[str]) -> set[int]:
    """Where a buyer block opens.

    Sr./Sra. at the top of the page is the shop when it owns the only header
    NIF, or when a later heading names the buyer. Sr. João after the shop
    name, or Sr. João Silva with another NIF below, is the buyer.
    """
    header = _non_footer_indexes(lines)
    def header_nifs_after(index: int) -> int:
        count = 0
        for later in range(index + 1, len(lines)):
            if later not in header:
                continue
            count += sum(1 for match in NIF_BARE.finditer(lines[later]) if _looks_like_nif(match.group(1)))
        return count

    non_sr = [
        index for index, line in enumerate(lines)
        if index in header and _is_buyer_header_line(line) and not _sr_tokens(line)
    ]
    sr_lines = [
        index for index, line in enumerate(lines)
        if index in header and _sr_tokens(line) and _is_buyer_header_line(line)
    ]
    starts = set(non_sr)
    first_content = next((index for index, raw in enumerate(lines) if raw.strip()), None)
    for index in sr_lines:
        later_heading = any(other > index for other in non_sr) or any(other > index for other in sr_lines)
        if later_heading:
            continue
        if first_content == index and header_nifs_after(index) < 2:
            continue
        if header_nifs_after(index) >= 1:
            starts.add(index)
    return starts


def _line_blocks(lines: list[str]) -> list[str]:
    """seller, buyer, or footer. A blank line or the buyer's NIF line closes the block."""
    starts = _buyer_start_indexes(lines)
    blocks: list[str] = []
    mode = "seller"
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            blocks.append(mode)
            continue
        if _FOOTER_LINE.search(stripped):
            mode = "footer"
        elif index in starts:
            mode = "buyer"
        elif _TOTAL_LINE.match(stripped):
            mode = "footer"
        elif mode == "buyer" and _SELLER_SECTION.match(_normalise_buyer_line(stripped)):
            mode = "seller"
        elif mode == "buyer" and _shop_after_address(lines, index):
            mode = "seller"
        blocks.append(mode)
        # The buyer's own NIF line closes the block. A phone number does not.
        labelled_nif = bool(re.search(r"(?i)\b(?:nif|nipc|contribuinte)\b", stripped) and re.search(r"\b\d{9}\b", stripped))
        valid_nif = any(_looks_like_nif(match.group(1)) for match in NIF_BARE.finditer(stripped))
        if mode == "buyer" and (labelled_nif or valid_nif):
            mode = "seller"
    return blocks


def _shop_after_address(lines: list[str], index: int) -> bool:
    """A shop name after the buyer's address starts the issuer, who has no NIF yet."""
    line = lines[index].strip()
    if not line or _is_buyer_header_line(line) or re.search(r"\d", line):
        return False
    previous = ""
    for earlier in range(index - 1, -1, -1):
        if lines[earlier].strip():
            previous = lines[earlier].strip()
            break
    return bool(re.search(r"\d", previous))


def _plain_nif_line(line: str) -> bool:
    """A NIF line that is not the buyer's Contribuinte or NIPC."""
    if re.search(r"(?i)cliente|adquirente|consumidor|nipc|contribuinte", line):
        return False
    return bool(re.search(r"(?i)\bnif\b", line) and re.search(r"\b\d{9}\b", line))


def _shop_before(lines: list[str], index: int) -> bool:
    """True when a shop line sits above the buyer heading (flattened columns)."""
    heading = index
    for earlier in range(index, -1, -1):
        if _is_buyer_header_line(lines[earlier]):
            heading = earlier
            break
    for earlier in range(heading):
        raw = lines[earlier].strip()
        if raw and not _is_buyer_header_line(raw):
            return True
    return False


def _next_plain_nif(lines: list[str], index: int) -> bool:
    for later in lines[index + 1 :]:
        if not later.strip():
            continue
        return _plain_nif_line(later)
    return False


def _nearer_role(segment: str) -> Optional[str]:
    """The last buyer or seller word in the text just before a NIF."""
    role: Optional[str] = None
    for match in re.finditer(
        r"(?i)emitente|fornecedor|vendedor|nipc|contribuinte|cliente|adquirente|consumidor",
        _normalise_buyer_line(segment),
    ):
        word = match.group(0).lower()
        role = "buyer" if word in {"cliente", "adquirente", "consumidor"} else "seller"
    return role


def _nif_hits(text: str) -> list[tuple[str, str, bool]]:
    """(role, nif, labelled) in reading order.

    NIPC and Contribuinte are issuer evidence only outside a buyer block.
    A labelled NIF beats a bare number on an earlier line (a phone, an invoice
    number, a terminal id). Emitente on the same line still names the issuer.
    """
    lines = text.splitlines()
    blocks = _line_blocks(lines)
    hits: list[tuple[str, str, bool]] = []
    for index, (line, block) in enumerate(zip(lines, blocks)):
        previous = 0
        for match in NIF_BARE.finditer(line):
            digits = match.group(1)
            if not _looks_like_nif(digits):
                continue
            segment = line[previous:match.start()]
            previous = match.end()
            nearer = _nearer_role(segment)
            labelled = bool(_NIF_LABEL.search(segment))
            seller_word = bool(re.search(r"(?i)emitente|fornecedor|vendedor", segment))
            if seller_word and nearer == "seller":
                role = "seller"
            elif block == "buyer" and _plain_nif_line(line) and _next_plain_nif(lines, index) and _shop_before(lines, index):
                role = "seller"
            elif nearer == "buyer" or block == "buyer":
                role = "buyer"
            elif block == "footer":
                role = "footer"
            else:
                role = "seller"
            hits.append((role, digits, labelled))
    return hits


def _nif_prefix_ok(nif: str) -> bool:
    """45… is a non-resident prefix. Other 4… numbers are not a NIF prefix."""
    return nif.startswith("45") or nif[0] in "12356789"


def _looks_like_nif(nif: str) -> bool:
    if len(nif) != 9 or not nif.isdigit() or not _nif_prefix_ok(nif):
        return False
    # Mod-11 check digit.
    total = sum(int(digit) * weight for digit, weight in zip(nif[:8], range(9, 1, -1)))
    check = 11 - total % 11
    return (0 if check >= 10 else check) == int(nif[8])


def _is_origin_line(line: str) -> bool:
    return bool(_ORIGIN_LINE.match(line or ""))


def _clear_title_type(line: str) -> Optional[str]:
    """A suggestion, and only when the heading itself is unambiguous."""
    if re.match(r"^\s*fatura\s+simplificada\b", line, re.IGNORECASE):
        return "FS"
    if re.match(r"^\s*fatura\s*/\s*recibo\b|^\s*fatura[\s-]+recibo\b", line, re.IGNORECASE):
        return "FR"
    if _NOTA_TITLE.match(line) and re.search(r"cr[eé]dito", line, re.IGNORECASE):
        return "NC"
    if _NOTA_TITLE.match(line) and re.search(r"d[eé]bito", line, re.IGNORECASE):
        return "ND"
    if re.match(r"^\s*fatura\b", line, re.IGNORECASE) and not re.search(
        r"retificativa|rectificativa|anula|origem",
        line,
        re.IGNORECASE,
    ):
        return "FT"
    return None


def _heading_kind(line: str) -> Optional[tuple[str, str]]:
    """(NC or ND, text after the heading) when the line opens with that heading."""
    for kind, pattern in (("ND", _ND_HEAD), ("NC", _NC_HEAD)):
        match = pattern.match(line)
        if match:
            return kind, line[match.end() :]
    return None


def _remainder_is_qualifier(rest: str) -> bool:
    """Prose after the heading, with no document id. 'só mediante devolução' is one."""
    if re.search(r"\d", rest):
        return False
    return bool(re.search(r"[A-Za-zÀ-ÿ]", rest))


def _nota_kind(line: str) -> Optional[str]:
    """NC or ND when this line is the document's own credit or debit title.

    A heading followed only by prose is a qualifier, not a title. A sentence
    such as 'é uma nota de crédito' is a veto, not a title.
    """
    if not line or _is_origin_line(line) or _FUTURE_MENTION.search(line):
        return None
    heading = _heading_kind(line)
    if heading is None:
        return None
    kind, rest = heading
    if _remainder_is_qualifier(rest):
        return None
    return kind


def _find_nota(lines: list[str]) -> Optional[tuple[str, str]]:
    """(kind, title text). A wrapped 'Nota de' / 'crédito …' is one title."""
    for line in lines:
        kind = _nota_kind(line)
        if kind:
            return kind, line
    for index in range(len(lines) - 1):
        if _is_origin_line(lines[index]):
            continue
        if re.match(r"^\s*n[o0]ta\s+de\s*$", lines[index], re.IGNORECASE):
            combined = f"{lines[index]} {lines[index + 1]}"
            kind = _nota_kind(combined)
            if kind:
                return kind, combined
    return None


def _line_has_credit_series(line: str) -> bool:
    """An NC/ND document id. 'Cabo NC 3m' and 'Plano nc 2026' are not one."""
    for match in _NC_SERIES.finditer(line or ""):
        number = match.group("number")
        if re.fullmatch(r"\d{1,3}[A-Za-z]{1,3}", number):
            continue
        if re.fullmatch(r"20\d{2}", number):
            continue
        if "/" in number or "/" in match.group(0) or re.search(r"\d", number):
            return True
    return False


def _printed_negative_total(lines: list[str]) -> bool:
    """A trailing minus or parentheses on the total. A glued hyphen is not one."""
    for line in lines:
        if DISCOUNT.search(line) and not STRONG_TOTAL.search(line):
            continue
        if not STRONG_TOTAL.search(line) and not PAYMENT_TOTAL.search(line):
            continue
        usable = _amount_line(line, STRONG_TOTAL if STRONG_TOTAL.search(line) else PAYMENT_TOTAL)
        for match in MONEY.finditer(usable):
            amount = _amount_from_match(usable, match)
            if amount is not None and amount < 0:
                return True
    return False


def _page_vetoes_purchase(text: str, lines: list[str]) -> bool:
    if _CREDIT_DEBIT_SIGNAL.search(text or ""):
        return True
    if _printed_negative_total(lines):
        return True
    return any(_line_has_credit_series(line) for line in lines)


def _is_purchase_line(line: str) -> bool:
    return bool(_PURCHASE_LINE.match(line or ""))


def _purchase_series(number: Optional[str]) -> bool:
    return bool(number and re.match(r"^(?:FT|FR|FS)\b", number.strip(), re.IGNORECASE))


def _series_number(line: str, *, allow_credit: bool, allow_purchase: bool) -> Optional[str]:
    """A series number on this line. A citation, a ref, and an origin line do not count."""
    if not line or _is_origin_line(line):
        return None
    cleaned = _INLINE_REF.sub(" ", _REF_PAREN.sub(" ", line))
    nota = _nota_kind(line) is not None
    kept: list[re.Match[str]] = []
    for match in INVOICE_NO.finditer(cleaned):
        series = match.group("series").upper()
        number = match.group("number")
        if series in {"NC", "ND"} and not allow_credit:
            continue
        if series in {"NC", "ND"} and "/" not in number and not nota:
            continue
        formatted = _invoice_number_from_match(match)
        if not allow_credit and re.match(r"^(?:NC|ND)\b", formatted, re.IGNORECASE):
            continue
        if not allow_purchase and _purchase_series(formatted):
            continue
        if series in {"FT", "FR", "FS"} and not allow_purchase:
            continue
        del number
        kept.append(match)
    if not kept:
        return None
    introduced = [
        match
        for match in kept
        if _NUMBER_INTRO.search(cleaned[max(0, match.start() - 20) : match.start()])
    ]
    chosen = introduced[-1] if introduced else min(kept, key=lambda match: match.start())
    formatted = _invoice_number_from_match(chosen)
    if not allow_purchase and _purchase_series(formatted):
        return None
    if not allow_credit and re.match(r"^(?:NC|ND)\b", formatted, re.IGNORECASE):
        return None
    return formatted


def _suggestions(text: str) -> tuple[Optional[str], Optional[str]]:
    """Type and number hints. A credit signal never yields FT, FS or FR.

    The number comes only from the same line as the title that produced the
    type. The line under that title is not used. In doubt the number is blank,
    and a credit note never keeps an FT-series number. A qualifier plus a
    purchase title suggests nothing.
    """
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    nota = _find_nota(lines)
    if nota is not None:
        kind, title = nota
        number = _series_number(title, allow_credit=True, allow_purchase=False)
        if _purchase_series(number):
            number = None
        return kind, number

    if _page_vetoes_purchase(text, lines):
        has_purchase = any(
            _is_purchase_line(line) and not _is_origin_line(line) and _clear_title_type(line)
            for line in lines
        )
        if not has_purchase:
            for line in lines:
                if _is_origin_line(line) or _is_purchase_line(line):
                    continue
                if re.match(r"^\s*(?:NC|ND)\b", line, re.IGNORECASE):
                    number = _series_number(line, allow_credit=True, allow_purchase=False)
                    if number and not _purchase_series(number):
                        return None, number
        return None, None

    title: Optional[str] = None
    for line in lines:
        if _is_origin_line(line):
            continue
        if _TITLE_HEAD.match(line) or _NUMBER_HEAD.match(line):
            title = line
            break
    if title is None:
        return None, None
    suggested = _clear_title_type(title)
    title_is_credit_number = bool(re.match(r"^\s*(?:NC|ND)\b", title, re.IGNORECASE))
    allow_credit = suggested in {"NC", "ND"} or title_is_credit_number
    number = _series_number(title, allow_credit=allow_credit, allow_purchase=True)
    if suggested in {"NC", "ND"} and _purchase_series(number):
        number = None
    return suggested, number


def _amount_from_match(line: str, match: re.Match[str], *, credit: bool = False) -> Optional[Decimal]:
    """A minus counts only when whitespace (or the start of the line) precedes it.

    A hyphen glued to a label is never a minus, including on a credit note.
    `credit` is ignored. The document type, not the glyph, carries the sign.
    """
    del credit
    value = parse_pt_amount(match.group("amount"))
    if value is None:
        return None
    value = abs(value)
    if match.group("open") and match.group("close"):
        return -value
    if match.group("suffix"):
        return -value
    prefix = match.group("prefix") or ""
    if not prefix:
        return value
    before = line[: match.start("prefix")]
    if before == "" or before[-1].isspace():
        return -value
    return value


def _money_amounts(line: str, *, credit: bool = False) -> list[Decimal]:
    """Money tokens on one line. A number followed by % is a rate, not an amount."""
    amounts: list[Decimal] = []
    for match in MONEY.finditer(line):
        if line[match.end() :].lstrip().startswith("%"):
            continue
        amount = _amount_from_match(line, match, credit=credit)
        if amount is not None and amount != 0:
            amounts.append(amount)
    return amounts


def _amount_line(line: str, label: re.Pattern[str]) -> str:
    """Drop a discount that follows the labelled total. A discount line is not a total."""
    if DISCOUNT.search(line) and not label.search(line):
        return ""
    discount = DISCOUNT.search(line)
    labeled = label.search(line)
    if discount and labeled and discount.start() > labeled.start():
        return line[: discount.start()]
    return line


def _last_labeled_amount(
    lines: list[str], label: re.Pattern[str], *, credit: bool = False
) -> Optional[Decimal]:
    found: Optional[Decimal] = None
    for line in lines:
        if SKIP_TOTAL_LINE.search(line):
            continue
        if not label.search(line):
            continue
        amounts = _money_amounts(_amount_line(line, label), credit=credit)
        if amounts:
            found = amounts[-1]
    return found


def _largest_labeled_amount(
    lines: list[str], label: re.Pattern[str], *, credit: bool = False
) -> Optional[Decimal]:
    found: list[Decimal] = []
    for line in lines:
        if SKIP_TOTAL_LINE.search(line):
            continue
        if not label.search(line):
            continue
        amounts = _money_amounts(line, credit=credit)
        if amounts:
            found.append(amounts[-1])
    return max(found) if found else None


def _extract_vat(
    lines: list[str], *, credit: bool = False
) -> tuple[Optional[Decimal], Optional[Decimal], Optional[Decimal], list[dict]]:
    """Return (rate, vat amount, net, per-rate breakdown) from the tax summary.

    Receipts with several rates list one line per rate ("IVA 6% 10,00 0,60");
    those lines are summed. The rate is None when they differ.
    """
    rate: Optional[Decimal] = None
    vat_amount: Optional[Decimal] = None
    net_amount: Optional[Decimal] = None
    breakdown: list[dict] = []
    for line in lines:
        if VAT_SKIP.search(line) or not VAT_LABEL.search(line):
            continue
        amounts = _money_amounts(line, credit=credit)
        rate_match = RATE_IN_LINE.search(line)
        if not amounts and not rate_match:
            continue
        if rate_match:
            rate = Decimal(rate_match.group(1)).quantize(Decimal("0.01"))
        if rate_match and len(amounts) >= 2:
            net_amount = amounts[-2]
            vat_amount = amounts[-1]
            breakdown.append({"rate": rate, "net": net_amount, "vat": vat_amount})
        elif amounts:
            vat_amount = amounts[-1]
            net_amount = None
    if len(breakdown) > 1:
        rates = {entry["rate"] for entry in breakdown}
        rate = rates.pop() if len(rates) == 1 else None
        net_amount = sum((entry["net"] for entry in breakdown), Decimal("0"))
        vat_amount = sum((entry["vat"] for entry in breakdown), Decimal("0"))
    return rate, vat_amount, net_amount, breakdown


def _fold_letters(value: str) -> str:
    decomposed = unicodedata.normalize("NFD", value)
    return "".join(char for char in decomposed if unicodedata.category(char) != "Mn").lower()


def _invoice_number_from_match(match: re.Match[str]) -> str:
    series = match.group("series").upper()
    number = match.group("number").strip()
    # "FT FT2026/1" already carries the series. Do not write "FT FT2026/1".
    if series in _SERIES_CODES and not number.upper().startswith(series):
        return f"{series} {number}"[:100]
    return number[:100]


def _month_number(token: str) -> Optional[int]:
    return _PT_MONTHS.get(_fold_letters(token).rstrip("."))


def _date_spans(line: str) -> list[tuple[int, int, date]]:
    found: list[tuple[int, int, date]] = []

    def add(start: int, end: int, parsed: Optional[date]) -> None:
        if parsed is None:
            return
        for old_start, old_end, _old in found:
            if start < old_end and end > old_start:
                return
        found.append((start, end, parsed))

    for match in DATE_PT_TEXT.finditer(line):
        month = _month_number(match.group(2))
        parsed = _safe_date(int(match.group(3)), month, int(match.group(1))) if month else None
        add(match.start(), match.end(), parsed)
    for match in DATE_PT_ABBR.finditer(line):
        month = _month_number(match.group(2))
        parsed = _safe_date(int(match.group(3)), month, int(match.group(1))) if month else None
        add(match.start(), match.end(), parsed)
    for match in DATE_YMD.finditer(line):
        year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
        add(match.start(), match.end(), _safe_date(year, month, day))
    for match in DATE_DMY.finditer(line):
        if match.group(3).__len__() == 2 and DATE_BROKEN_YEAR.match(line, match.start()):
            continue
        first, second, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
        if year < 100:
            year += 2000
        add(match.start(), match.end(), _safe_date(year, second, first) or _safe_date(year, first, second))
    for match in DATE_BROKEN_YEAR.finditer(line):
        first, second = int(match.group(1)), int(match.group(2))
        year = int(match.group(3) + match.group(4))
        add(match.start(), match.end(), _safe_date(year, second, first) or _safe_date(year, first, second))
    return found


def _dates_on_line(line: str) -> list[tuple[str, date]]:
    """Each date takes the label written just before it, so one line can hold both."""
    spans = _date_spans(line)
    classified: list[tuple[str, date]] = []
    cursor = 0
    letterhead = bool(_LETTERHEAD.match(line.strip()))
    for start, end, parsed in spans:
        prefix = line[cursor:start]
        if _DUE_LABEL.search(prefix):
            kind = "due"
        elif _ISSUE_LABEL.search(prefix):
            kind = "issue"
        elif letterhead:
            kind = "letterhead"
        else:
            kind = "other"
        classified.append((kind, parsed))
        cursor = end
    return classified


def _choose_date(text: str) -> tuple[Optional[date], bool]:
    """Issue label wins over a due date or a letterhead date.

    Two different issue dates, or two different unlabelled dates, are ambiguous.
    """
    buckets: dict[str, list[date]] = {"issue": [], "other": [], "letterhead": []}
    for raw in text.splitlines() or [text]:
        line = raw.strip()
        if not line:
            continue
        for kind, parsed in _dates_on_line(line):
            if kind == "due":
                continue
            buckets[kind].append(parsed)
    for kind in ("issue", "other", "letterhead"):
        unique: list[date] = []
        for item in buckets[kind]:
            if item not in unique:
                unique.append(item)
        if unique:
            return unique[0], len(unique) > 1
    return None, False


def _parse_date(text: str) -> Optional[date]:
    chosen, _ambiguous = _choose_date(text)
    return chosen


def _safe_date(year: int, month: int, day: int) -> Optional[date]:
    try:
        parsed = date(year, month, day)
    except ValueError:
        return None
    if parsed.year < 1990 or parsed > date.today():
        return None
    return parsed


def _is_disclaimer(cleaned: str) -> bool:
    """A test banner is not the merchant. A company that merely contains 'teste' is."""
    if not _DISCLAIMER_LINE.search(cleaned):
        return False
    if _COMPANY_SUFFIX.search(cleaned) and not re.search(
        r"(?i)n[aã]o\s+[eé]\s+(?:uma?\s+)?(?:fatura|factura|recibo)", cleaned
    ):
        return False
    return True


def _line_is_role_not_merchant(cleaned: str) -> bool:
    """A till, an operator or a price line. A company of that name is kept."""
    if _COMPANY_SUFFIX.search(cleaned):
        return False
    if re.match(r"(?i)^(?:cliente|adquirente)\s*:", cleaned):
        return True
    if re.match(r"(?i)^(?:cliente|adquirente)\s*$", cleaned):
        return True
    if re.match(r"(?i)^operador\s*:", cleaned):
        return True
    if re.match(r"(?i)^caixa\s*(?::|\d)", cleaned):
        return True
    if re.match(r"(?i)^pre[cç]os?\s*(?:c/|com\b|incl)", cleaned):
        return True
    return bool(re.match(r"(?i)^(?:telefone|tel|tlm|capital\s+social)\b", cleaned))


def _is_postcode_or_city(cleaned: str) -> bool:
    if _CITY_ONLY.match(cleaned):
        return True
    match = re.match(r"^(\d{4}-\d{3})(?:\s+(.*))?$", cleaned)
    if not match:
        return False
    rest = (match.group(2) or "").strip(" .")
    return not rest or bool(_CITY_ONLY.match(rest))


def _vendor_candidate(line: str) -> Optional[str]:
    cleaned = re.sub(r"\s+", " ", line).strip(" -·•|")
    if len(cleaned) < 3 or len(cleaned) > 80:
        return None
    if _COMPANY_SUFFIX.search(cleaned):
        if SKIP_VENDOR.match(cleaned):
            return None
    elif (
        SKIP_VENDOR.match(cleaned)
        or _is_disclaimer(cleaned)
        or _line_is_role_not_merchant(cleaned)
        or _is_postcode_or_city(cleaned)
    ):
        return None
    if re.fullmatch(r"[\d\s./:-]+", cleaned):
        return None
    compact = re.sub(r"\s", "", cleaned)
    if NIF_BARE.fullmatch(compact):
        return None
    if MONEY.search(cleaned) and not re.search(r"[A-Za-zÀ-ú]{3,}", cleaned):
        return None
    return cleaned[:255]


def _guess_vendor(lines: list[str]) -> tuple[Optional[str], bool]:
    """(name, low_certainty).

    The first plausible line in the first 12 wins. A case-sensitive company
    suffix on that line is the only thing that marks it certain. A later
    suffix, or the line above a NIF, does not replace it.
    """
    for line in lines[:12]:
        name = _vendor_candidate(line)
        if not name:
            continue
        return name, _COMPANY_SUFFIX.search(name) is None
    return None, True


def _nearest_vat_rate(rate: Decimal) -> Optional[Decimal]:
    for official in PT_VAT_RATES:
        if abs(rate - official) <= Decimal("0.50"):
            return official
    return None


def extract_fields(text: str) -> ExtractedFields:
    """Turn raw OCR/PDF text into invoice fields. Always review-friendly."""
    result = ExtractedFields()
    if not text or not text.strip():
        result.confidence = 0
        result.needs_review = True
        return result

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    credit = False
    result.vendor_name, result.vendor_low_certainty = _guess_vendor(lines)
    result.vendor_nif = extract_portuguese_nif(text)
    result.document_date, ambiguous_date = _choose_date(text)

    suggested_type, suggested_number = _suggestions(text)
    result.invoice_number = None
    result.document_type = "unclassified"
    result.suggested_type = suggested_type
    result.suggested_invoice_number = suggested_number

    vat_rate, vat_amount, vat_net, breakdown = _extract_vat(lines, credit=credit)
    result.vat_rate = vat_rate
    result.vat_amount = vat_amount
    result.net_amount = vat_net
    mixed_rates = len(breakdown) > 1
    if mixed_rates:
        result.vat_breakdown = [
            {key: str(value) for key, value in entry.items()} for entry in breakdown
        ]

    result.gross_amount = _last_labeled_amount(lines, STRONG_TOTAL, credit=credit)
    if result.gross_amount is None:
        result.gross_amount = _largest_labeled_amount(lines, PAYMENT_TOTAL, credit=credit)

    net_match = None if mixed_rates else NET_LINE.search(text)
    if net_match:
        labeled_net = parse_pt_amount(net_match.group(1))
        if labeled_net is not None:
            result.net_amount = labeled_net

    # Amounts are stored non-negative. A printed minus, a trailing minus, or
    # parentheses are an uncertain sign. They never set the document type.
    printed_minus = any(
        value is not None and value < 0
        for value in (result.gross_amount, result.net_amount, result.vat_amount)
    )
    for field in ("gross_amount", "net_amount", "vat_amount"):
        value = getattr(result, field)
        if value is not None:
            setattr(result, field, abs(value))

    if result.gross_amount is not None and result.vat_amount is not None and result.net_amount is None:
        result.net_amount = (result.gross_amount - result.vat_amount).quantize(Decimal("0.01"))
    if result.gross_amount is not None and result.net_amount is not None and result.vat_amount is None:
        vat = (result.gross_amount - result.net_amount).quantize(Decimal("0.01"))
        if result.gross_amount < 0 or vat >= 0:
            result.vat_amount = vat

    if (
        result.net_amount
        and result.vat_amount
        and result.vat_rate is None
        and not mixed_rates
        and abs(result.net_amount) > 0
    ):
        guessed = (abs(result.vat_amount) / abs(result.net_amount) * 100).quantize(Decimal("0.01"))
        result.vat_rate = _nearest_vat_rate(guessed) or guessed

    amounts_conflict = (
        result.net_amount is not None
        and result.vat_amount is not None
        and result.gross_amount is not None
        and abs(result.net_amount + result.vat_amount - result.gross_amount) > Decimal("0.01")
    )

    filled = sum(
        1
        for value in (
            result.vendor_name,
            result.vendor_nif,
            result.document_date,
            result.gross_amount,
            result.vat_amount,
        )
        if value is not None
    )
    result.confidence = min(95.0, 20.0 * filled)
    if result.vendor_low_certainty:
        result.confidence = min(result.confidence, 60.0)
    # No AT QR on this path, so the row always waits for a person.
    result.needs_review = True
    del ambiguous_date, printed_minus, amounts_conflict, filled
    return result


def extracted_to_json(fields: ExtractedFields, extra: Optional[dict] = None) -> str:
    payload = {"extractor": "oss-pt", "fields": fields.to_raw_dict()}
    if extra:
        payload.update(extra)
    return json.dumps(payload, ensure_ascii=False)
