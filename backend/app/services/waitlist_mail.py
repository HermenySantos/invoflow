"""One confirmation after a new waitlist signup. Resend is optional.

The message only says the address is on the list. It does not promise another
email, a price, or a legal basis. Failures are logged without the API key or
the address.
"""

import html
import logging

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)

RESEND_EMAILS_URL = "https://api.resend.com/emails"
MAIL_FROM = "Invoflow <contacto@invoflow.pt>"
REPLY_TO = "contacto@invoflow.pt"
TIMEOUT_SECONDS = 10.0

_PT_SUBJECT = "Está na lista da Invoflow"
_EN_SUBJECT = "You're on the Invoflow list"
_SIGNATURE = f"Invoflow\n{REPLY_TO}"


class Confirmation:
    def __init__(self, language: str, subject: str, paragraphs: tuple[str, ...]):
        self.language = language
        self.subject = subject
        self.text = "\n\n".join(paragraphs) + "\n"
        self.html = _html(language, paragraphs)


def confirmation_for(lang) -> Confirmation:
    """Portuguese by default. English only when the landing sent lang=en."""
    if isinstance(lang, str) and lang.strip().lower() == "en":
        return Confirmation(
            "en",
            _EN_SUBJECT,
            (
                "Thanks. Your email is on the Invoflow list.",
                "If this request wasn't yours, you can ignore this message.",
                _SIGNATURE,
            ),
        )
    return Confirmation(
        "pt",
        _PT_SUBJECT,
        (
            "Obrigado. O seu email está na lista da Invoflow.",
            "Se este pedido não foi seu, pode ignorar esta mensagem.",
            _SIGNATURE,
        ),
    )


def _html(language: str, paragraphs: tuple[str, ...]) -> str:
    lang = "en" if language == "en" else "pt-PT"
    blocks = []
    for paragraph in paragraphs:
        lines = "<br>".join(html.escape(line) for line in paragraph.split("\n"))
        blocks.append(f"<p>{lines}</p>")
    return f'<!DOCTYPE html><html lang="{lang}"><body>{"".join(blocks)}</body></html>'


async def send_waitlist_confirmation(email: str, lang, signup_id: str) -> None:
    """Send after the row is stored. Never raises; the signup response stays success."""
    api_key = get_settings().resend_api_key.strip()
    if not api_key:
        return
    message = confirmation_for(lang)
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
            response = await client.post(
                RESEND_EMAILS_URL,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Idempotency-Key": signup_id,
                },
                json={
                    "from": MAIL_FROM,
                    "to": [email],
                    "reply_to": [REPLY_TO],
                    "subject": message.subject,
                    "text": message.text,
                    "html": message.html,
                },
            )
        if response.status_code >= 400:
            logger.warning(
                "Waitlist confirmation was not accepted (HTTP %s)",
                response.status_code,
            )
    except Exception as exc:
        logger.warning("Waitlist confirmation was not sent (%s)", type(exc).__name__)
