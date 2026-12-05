import re
import unicodedata
from dataclasses import dataclass
from pydantic import BaseModel, Field, field_validator, model_validator
from typing import Optional
from datetime import datetime, date
from decimal import Decimal, ROUND_HALF_UP


class UploadUrlRequest(BaseModel):
    """Request for a presigned upload URL."""
    filename: str = Field(..., min_length=1, max_length=255)
    content_type: str = Field(..., pattern=r"^(image/[A-Za-z0-9.+-]+|application/pdf)$")
    # Signed into the presigned PUT. Over the cap is rejected by the route as 413.
    file_size: int = Field(..., ge=1)


class UploadUrlResponse(BaseModel):
    """Response with presigned upload URL."""
    upload_url: str
    storage_key: str
    expires_in: int = 300  # 5 minutes


class DocumentCreate(BaseModel):
    """Create a new document after file upload."""
    storage_key: str = Field(..., min_length=1, max_length=500)
    original_filename: str = Field(..., min_length=1, max_length=255)
    mime_type: str = Field(..., pattern=r"^(image/[A-Za-z0-9.+-]+|application/pdf)$")
    file_size: Optional[int] = Field(default=None, ge=0)


_AMOUNT_TOLERANCE = Decimal("0.01")
_CENT = Decimal("0.01")
AMOUNT_MISMATCH_DETAIL = "O valor líquido mais o IVA tem de ser igual ao total."
TYPE_REQUIRED_DETAIL = "Indique o tipo de documento antes de o marcar como pronto."
NULL_TYPE_DETAIL = "O tipo de documento não pode ficar vazio."
SERIES_MISMATCH_DETAIL = "O n.º do documento não corresponde ao tipo indicado."
SERIES_OVERRIDE_WARNING = (
    "O n.º não corresponde ao tipo. Confirme só se for o par impresso no documento."
)
CONCRETE_DOCUMENT_TYPES = ("FT", "FR", "FS", "ND", "NC")
DOCUMENT_TYPES = (*CONCRETE_DOCUMENT_TYPES, "unclassified")
# The printed-pair flag may only cross codes inside this family.
INVOICE_FAMILY = frozenset({"FT", "FS", "FR"})
# The code, then a run of non-alphanumerics or the end. Every such run is a
# separator ("NC 2026/5", "NC. 2026/5", "NC;2026/5", "NC(2026)5", "NC°1"),
# except a title-case or lowercase code whose run has a dot and is not followed
# by a letter: "Fr.12", "Fr. 12" and "nd.2026" are abbreviations, "fr.a" is not.
_SERIES_SEPARATED = re.compile(
    r"^(?P<code>FT|FS|FR|NC|ND)(?P<sep>[\W_]+|$)",
    re.IGNORECASE,
)
# "NCA/5": the code, one extra letter, then / . or -. Whitespace does not count,
# so "FRA 2026/12" is vendor numbering.
_SERIES_GLUED_LETTER = re.compile(
    r"^(?P<code>FT|FS|FR|NC|ND)[A-Za-z](?=[/.\-])",
    re.IGNORECASE,
)
# Glued NC/ND digits. A separator after the digits always counts ("NC2026/5",
# "NC1/5"). Two or more digits count with nothing after ("NC2026", "NC001",
# "ND2026"). One digit counts only when whitespace continues the number
# ("NC1 2026"). A bare "NC1" does not. FT/FS/FR glued to digits stay vendor
# numbering ("FS2026/12", "FT2026/1").
_SERIES_GLUED_DIGIT = re.compile(
    r"^(?P<code>NC|ND)(?:\d+(?=[/.\-])|\d{2,}|\d(?=\s))",
    re.IGNORECASE,
)
# "N/C", "N.C", "N-C", "N C A/5", "N.C. A/5".
_SERIES_SPLIT = re.compile(
    r"^(?P<c1>[A-Za-z])[\s./\-]+(?P<c2>[A-Za-z])(?=[\s/.\-]|$)",
)
# Cyrillic and Greek letters that stand in for the Latin series codes.
# U+041D (Н) folds to N so "НC" is the NC series.
_CONFUSABLES = str.maketrans(
    {
        chr(code): latin
        for code, latin in (
            (0x0391, "A"), (0x03B1, "a"),  # Greek alpha
            (0x0392, "B"), (0x03B2, "b"),
            (0x0395, "E"), (0x03B5, "e"),
            (0x0396, "Z"), (0x03B6, "z"),
            (0x0397, "H"), (0x03B7, "h"),
            (0x0399, "I"), (0x03B9, "i"),
            (0x039A, "K"), (0x03BA, "k"),
            (0x039C, "M"), (0x03BC, "m"),
            (0x039D, "N"), (0x03BD, "n"),
            (0x039F, "O"), (0x03BF, "o"),
            (0x03A1, "P"), (0x03C1, "p"),
            (0x03A4, "T"), (0x03C4, "t"),
            (0x03A5, "Y"), (0x03C5, "y"),
            (0x03A7, "X"), (0x03C7, "x"),
            (0x0410, "A"), (0x0430, "a"),  # Cyrillic a
            (0x0412, "B"), (0x0432, "b"),
            (0x0415, "E"), (0x0435, "e"),
            (0x041A, "K"), (0x043A, "k"),
            (0x041C, "M"), (0x043C, "m"),
            (0x041D, "N"), (0x043D, "n"),  # Н, the H-shaped letter, read here as N
            (0x041E, "O"), (0x043E, "o"),
            (0x0420, "P"), (0x0440, "p"),
            (0x0421, "C"), (0x0441, "c"),
            (0x0422, "T"), (0x0442, "t"),
            (0x0423, "Y"), (0x0443, "y"),
            (0x0425, "X"), (0x0445, "x"),
            (0x0406, "I"), (0x0456, "i"),
            (0x0407, "I"), (0x0457, "i"),
            (0x0408, "J"), (0x0458, "j"),
            (0x0274, "N"),  # ɴ small capital n
            (0x1D04, "C"),  # ᴄ small capital c
            (0xA730, "F"),  # ꜰ
            (0x1D1B, "T"),  # ᴛ
            (0xA731, "S"),  # ꜱ
            (0x0280, "R"),  # ʀ
            (0x1D05, "D"),  # ᴅ
            (0xA4E0, "N"),  # ꓠ Lisu na, the N lookalike
            (0xA4DA, "C"),  # ꓚ Lisu ca, the C lookalike
        )
    }
)
# Unicode hyphens and slashes that should be the ASCII series separators.
_HYPHEN_SLASH = str.maketrans(
    {
        "\u2010": "-",
        "\u2011": "-",
        "\u2012": "-",
        "\u2013": "-",
        "\u2014": "-",
        "\u2015": "-",
        "\u2212": "-",
        "\ufe58": "-",
        "\ufe63": "-",
        "\uff0d": "-",
        "\u2044": "/",
        "\u2215": "/",
        "\u29f8": "/",
        "\uff0f": "/",
    }
)


def fold_series_text(value: Optional[str]) -> str:
    """Normalise a document number before the series token is read.

    º becomes ° before NFKC, which would turn it into the letter o. NFKC,
    then format characters (zero-width space, BOM, soft hyphen) are
    dropped. Greek, Cyrillic, small-cap and Lisu lookalikes fold to Latin.
    Accents fold away (Ń/Ć). Unicode hyphens and slashes become ASCII.
    """
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", str(value).replace("\u00ba", "\u00b0"))
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
    text = text.translate(_CONFUSABLES)
    text = unicodedata.normalize("NFD", text)
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    text = text.translate(_HYPHEN_SLASH)
    return text.strip()


# A code glued to letters or digits ("FTA/5", "FTA 2026/5", "FT2026/12",
# "FTFT/1"). The identity always splits it off. The series check counts it
# only under its glued-digit and glued-letter rules.
_GLUED_CODE = re.compile(r"^(?P<code>FT|FS|FR|NC|ND)(?P<run>[A-Za-z0-9]+)", re.IGNORECASE)


@dataclass(frozen=True)
class ParsedNumber:
    """A document number read once, for the series check and the e-Fatura identity.

    code is FT, FS, FR, NC or ND when one is split off the front (always
    upper case). series and seq keep their letter case, because AT allows
    both 'A' and 'a' as distinct series. Inner whitespace is collapsed and
    there are no spaces next to '/'. seq is the part after the last '/',
    without leading zeros. is_series is True when the series check reads code
    as the number's type. A code split off vendor numbering ('FT2026/1',
    'FTFT/1') has is_series False. glued_run is the letters and digits glued
    to the code ('A2026' for 'FRA2026/12'), empty when a separator follows
    the code.
    """

    code: Optional[str]
    series: str
    seq: Optional[str]
    is_series: bool
    glued_run: str = ""


# Punctuation that follows a space after the code starts the series:
# 'FT -A/5' is series '-A', not 'A'. 'FT-A/5' and 'FT - A/5' still split.
_SERIES_LEADING_MARK = re.compile(r"\s+(?P<mark>[^\s/]+)$")


def _split_code(text: str) -> tuple[Optional[str], str, bool, str]:
    separated = _SERIES_SEPARATED.match(text)
    if separated:
        code = separated.group("code")
        sep = separated.group("sep")
        follows = text[separated.end():separated.end() + 1]
        if code.isupper() or "." not in sep or follows.isalpha():
            rest = text[separated.end():]
            mark = _SERIES_LEADING_MARK.fullmatch(sep)
            if mark and follows.isalnum():
                rest = mark.group("mark") + rest
            return code.upper(), rest, True, ""
        return None, text, False, ""
    glued = _GLUED_CODE.match(text)
    if glued:
        counts = bool(_SERIES_GLUED_DIGIT.match(text) or _SERIES_GLUED_LETTER.match(text))
        return glued.group("code").upper(), text[glued.start("run"):], counts, glued.group("run")
    split = _SERIES_SPLIT.match(text)
    if split:
        code = (split.group("c1") + split.group("c2")).upper()
        if code in CONCRETE_DOCUMENT_TYPES:
            return code, re.sub(r"^[\W_]+", "", text[split.end():]), True, ""
    return None, text, False, ""


def parse_document_number(number: Optional[str]) -> ParsedNumber:
    """Split a document number into code, series and sequence."""
    code, rest, is_series, glued_run = _split_code(fold_series_text(number))
    rest = re.sub(r"\s+", " ", rest).strip()
    rest = re.sub(r"\s*/\s*", "/", rest)
    if "/" not in rest:
        return ParsedNumber(code, rest, None, is_series, glued_run)
    series, seq = rest.rsplit("/", 1)
    if seq.isdigit():
        seq = seq.lstrip("0") or "0"
    return ParsedNumber(code, series, seq, is_series, glued_run)


def invoice_series_prefix(number: Optional[str]) -> Optional[str]:
    """FT, FS, FR, NC or ND as a token at the start of a document number.

    Every run of non-alphanumerics after the code is a separator, and so are
    º and °: 'NC-A/5', 'NC.A/5', 'fr.a', 'NC.2026/5', 'NC. 2026/5',
    'NC;2026/5', 'NC(2026)5', 'NC[1]', 'NCº1'. The one exception is a
    title-case or lowercase code whose run holds a dot and is not followed by
    a letter, so 'FT.12' and 'NC.1' count and 'Fr.12', 'Fr. 12', 'Nc.12' and
    'nd.2026' do not. That case split keeps the abbreviations off the
    credit/invoice check.
    Also counts: 'NCA/5', 'N/C', 'N C A/5', 'NC2026/5', 'NC2026', 'NC001',
    'ND2026', 'NC1 2026'. Glued NC/ND digits count when a separator follows,
    when there are two or more digits, or when one digit is followed by a
    space. A bare 'NC1' does not.
    Does not count: 'frete 12' (letters continue after the code), 'fr001',
    'FS2026/12', 'FT2026/1', 'FRA2026/12', 'FRA 2026/12'.
    A number with no recognisable prefix is allowed with any type.
    """
    parsed = parse_document_number(number)
    return parsed.code if parsed.is_series else None


def series_disagrees(document_type: Optional[str], invoice_number: Optional[str]) -> bool:
    """True when a concrete type and the number's series token are different codes."""
    if document_type not in CONCRETE_DOCUMENT_TYPES:
        return False
    series = invoice_series_prefix(invoice_number)
    return series is not None and series != document_type


def _norm_type(value: Optional[str]) -> str:
    return fold_series_text(value).upper()


def _norm_number(value: Optional[str]) -> str:
    return fold_series_text(value).casefold()


def series_fields_changed(
    stored_type: Optional[str],
    stored_number: Optional[str],
    update: dict,
) -> bool:
    """True when this write changes the type or the number compared with the stored row."""
    if "document_type" in update and _norm_type(update.get("document_type")) != _norm_type(stored_type):
        return True
    if "invoice_number" in update and _norm_number(update.get("invoice_number")) != _norm_number(stored_number):
        return True
    return False


def crosses_credit_boundary(left: Optional[str], right: Optional[str]) -> bool:
    """True when one concrete code is an invoice and the other is NC or ND, or NC differs from ND.

    FT, FS and FR may differ from each other. An empty or non-concrete code does not cross.
    """
    a = (left or "").strip().upper()
    b = (right or "").strip().upper()
    if a not in CONCRETE_DOCUMENT_TYPES or b not in CONCRETE_DOCUMENT_TYPES:
        return False
    if a == b or (a in INVOICE_FAMILY and b in INVOICE_FAMILY):
        return False
    return True


def series_override_allowed(
    document_type: Optional[str],
    invoice_number: Optional[str],
    issued: Optional[tuple],
    at_typed: bool = False,
) -> bool:
    """The printed-pair flag applies only with no AT pair, and only inside {FT, FS, FR}.

    A QR pair, an e-Fatura pair, or a stored AT type (``at_typed``) makes the flag ignored.
    NC or ND on either side crosses the credit/debit boundary and is refused.
    """
    if issued is not None or at_typed:
        return False
    if document_type not in INVOICE_FAMILY:
        return False
    prefix = invoice_series_prefix(invoice_number)
    return prefix in INVOICE_FAMILY and prefix != document_type


def keeps_at_issued_pair(
    merged_type: Optional[str],
    merged_number: Optional[str],
    issued: Optional[tuple],
) -> bool:
    """True when the saved type and number are still the pair AT supplied."""
    if not issued:
        return False
    at_type, at_number = issued
    return _norm_type(merged_type) == _norm_type(at_type) and _norm_number(merged_number) == _norm_number(at_number)


def _round_cents(value):
    if value is None or value == "":
        return None
    return Decimal(str(value)).quantize(_CENT, rounding=ROUND_HALF_UP)


def amounts_are_consistent(net: Optional[Decimal], vat: Optional[Decimal], gross: Optional[Decimal]) -> bool:
    """Gross, net and IVA are non-negative. When all three are present, net + IVA matches gross.

    When net is missing, IVA cannot exceed gross (the implied net would be negative).
    """
    for amount in (net, vat, gross):
        if amount is not None and amount < 0:
            return False
    if net is None:
        if vat is not None and gross is not None and vat > gross:
            return False
        return True
    if vat is None or gross is None:
        return True
    return abs((net + vat) - gross) <= _AMOUNT_TOLERANCE


class DocumentUpdate(BaseModel):
    """Update extracted document fields."""
    vendor_name: Optional[str] = Field(None, max_length=255)
    vendor_nif: Optional[str] = Field(None, max_length=20)
    invoice_number: Optional[str] = Field(None, max_length=100)
    document_type: Optional[str] = Field(None, pattern=r"^(FT|FR|FS|ND|NC|unclassified)$")
    document_date: Optional[date] = None
    net_amount: Optional[Decimal] = Field(None, ge=0)
    vat_amount: Optional[Decimal] = Field(None, ge=0)
    gross_amount: Optional[Decimal] = Field(None, ge=0)
    vat_rate: Optional[Decimal] = Field(None, ge=0, le=100)
    status: Optional[str] = Field(None, pattern=r"^(pending|processing|ready|needs_review|accountant_review|failed)$")
    review_notes: Optional[str] = Field(None, max_length=1000)
    expense_category: Optional[str] = Field(None, max_length=50)
    irs_sector: Optional[str] = Field(None, max_length=50)
    # 0-100; send null to go back to the category rule.
    deductible_pct_override: Optional[int] = Field(None, ge=0, le=100)
    # Not a column. Honoured only when the row has no QR pair, no e-Fatura
    # pair and no stored AT type, and only for a mismatch inside {FT, FS, FR}.
    # The stored flag is series_mismatch_accepted.
    accept_series_mismatch: bool = False

    @field_validator("net_amount", "vat_amount", "gross_amount", mode="before")
    @classmethod
    def round_money(cls, value):
        return _round_cents(value)

    @model_validator(mode="after")
    def amounts_match(self) -> "DocumentUpdate":
        # A partial edit may leave the stored row inconsistent. Sending all
        # three amounts that do not add up is a complete, rejected triple.
        if not amounts_are_consistent(self.net_amount, self.vat_amount, self.gross_amount):
            raise ValueError(AMOUNT_MISMATCH_DETAIL)
        return self


class FieldConfidence(BaseModel):
    """Per-field OCR confidence scores."""
    vendor_name: Optional[float] = None
    vendor_nif: Optional[float] = None
    invoice_number: Optional[float] = None
    document_date: Optional[float] = None
    net_amount: Optional[float] = None
    vat_amount: Optional[float] = None
    gross_amount: Optional[float] = None
    vat_rate: Optional[float] = None


class LinkedAtPair(BaseModel):
    """Type and number of the e-Fatura invoice an import linked to this scan."""
    document_type: Optional[str] = None
    invoice_number: str


class EfaturaCopyCandidate(BaseModel):
    """Figures a copy of this link would write. Not stored on the receipt."""

    vendor_name: Optional[str] = None
    invoice_number: Optional[str] = None
    document_date: Optional[date] = None
    net_amount: Optional[Decimal] = None
    vat_amount: Optional[Decimal] = None
    gross_amount: Optional[Decimal] = None
    vat_rate: Optional[Decimal] = None


class EfaturaLinkNotice(BaseModel):
    """A consultation linked to this receipt. Amounts stay on the receipt until the user copies them."""

    source_key: str
    outcome: str
    warning: Optional[str] = None
    can_copy: bool = False
    # True only while an efatura_copy audit exists and the receipt still holds those figures.
    figures_copied: bool = False
    candidate: Optional[EfaturaCopyCandidate] = None


class EfaturaReview(BaseModel):
    """The receipt an e-Fatura row held for review may duplicate."""
    related_document_id: str
    related_invoice_number: Optional[str] = None
    related_vendor_name: Optional[str] = None
    # The related row is an e-Fatura row, not a scan.
    related_is_efatura: bool = False
    # Its AT number, when a user renumbered it.
    related_original_number: Optional[str] = None


class DocumentResponse(BaseModel):
    """Document response with all fields."""
    id: str
    user_id: str
    status: str
    storage_key: str
    original_filename: str
    mime_type: str
    file_size: Optional[int]
    
    # Extracted data
    vendor_name: Optional[str]
    vendor_nif: Optional[str]
    invoice_number: Optional[str]
    document_type: Optional[str] = None
    suggested_type: Optional[str] = None
    suggested_invoice_number: Optional[str] = None
    at_document_type: Optional[str] = None
    at_invoice_number: Optional[str] = None
    linked_at_pair: Optional[LinkedAtPair] = None
    efatura_link: Optional[EfaturaLinkNotice] = None
    efatura_review: Optional[EfaturaReview] = None
    document_date: Optional[date]
    net_amount: Optional[Decimal]
    vat_amount: Optional[Decimal]
    gross_amount: Optional[Decimal]
    vat_rate: Optional[Decimal]
    ocr_confidence: Optional[Decimal]
    
    # Per-field confidence (parsed from ocr_raw_response)
    field_confidence: Optional[FieldConfidence] = None
    
    # Review workflow
    review_notes: Optional[str] = None
    
    # Categorization
    expense_category: Optional[str] = None
    irs_sector: Optional[str] = None
    deductible_pct: int = 0                         # what the estimate uses
    deductible_pct_override: Optional[int] = None   # user-set, if any
    series_mismatch_accepted: bool = False
    
    # Validation warnings (populated per-request)
    validation_warnings: list[dict] = []
    fictional: bool = False
    
    # Computed
    period_tag: str
    quarter_tag: str
    
    # URLs
    file_url: Optional[str] = None
    thumbnail_url: Optional[str] = None
    
    # Timestamps
    created_at: datetime
    updated_at: datetime
    
    class Config:
        from_attributes = True


class DocumentListResponse(BaseModel):
    """Paginated list of documents."""
    documents: list[DocumentResponse]
    total: int
    page: int
    page_size: int
    has_more: bool
