"""Normalise a waitlist signup the same way the public form's Pages function did."""

import re
import unicodedata
from urllib.parse import urlsplit

EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
MAX_EMAIL = 200
MAX_TEXT = 200


def _hostname(domain: str) -> str | None:
    """The host a browser's URL parser would keep, or None when that parse throws."""
    if not domain or any(character.isspace() for character in domain):
        return None
    try:
        parsed = urlsplit(f"http://{domain}")
    except ValueError:
        return None
    host = parsed.hostname
    if not host:
        return None
    host = host.rstrip(".")
    if not host:
        return None
    try:
        return host.encode("idna").decode("ascii")
    except UnicodeError:
        return None


def normalize_email(value) -> str:
    """NFKC, trim, lowercase, then the domain the URL parser would use."""
    if not isinstance(value, str):
        value = "" if value is None else str(value)
    normalized = unicodedata.normalize("NFKC", value).strip().lower()
    at = normalized.rfind("@")
    if at <= 0:
        return normalized
    domain = normalized[at + 1 :]
    if domain.endswith("."):
        domain = domain[:-1]
    host = _hostname(domain)
    if host is None:
        return normalized
    return f"{normalized[:at]}@{host}"


def email_ok(email: str) -> bool:
    return len(email) <= MAX_EMAIL and EMAIL_RE.fullmatch(email) is not None


def clip(value) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip()[:MAX_TEXT]


def honeypot_filled(value) -> bool:
    """True when the hidden field has anything in it. A non-string counts as filled."""
    if value is None:
        return False
    if isinstance(value, str):
        return clip(value) != ""
    return True


def optional_text(value) -> str | None:
    if not isinstance(value, str):
        return None
    clipped = clip(value)
    return clipped or None
