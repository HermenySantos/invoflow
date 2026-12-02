"""One confirmation after a new waitlist signup. Resend is optional.

The message says the address is on the list and that a reply asks us to remove
it. It does not promise another email, a price, or a legal basis. Failures are
logged without the API key or the address.
"""

import asyncio
import html
import logging

import httpx

from app.core.config import get_settings
from app.models.waitlist import WaitlistSignup

logger = logging.getLogger(__name__)

RESEND_EMAILS_URL = "https://api.resend.com/emails"
MAIL_FROM = "Invoflow <contacto@invoflow.pt>"
REPLY_TO = "contacto@invoflow.pt"
# The whole Resend call, not each HTTP phase. A per-phase timeout can add up.
DEADLINE_SECONDS = 10.0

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
                "If this request wasn't yours, reply to this message and we will remove your email from the list.",
                _SIGNATURE,
            ),
        )
    return Confirmation(
        "pt",
        _PT_SUBJECT,
        (
            "Obrigado. O seu email está na lista da Invoflow.",
            "Se este pedido não foi seu, responda a esta mensagem para retirarmos o seu email da lista.",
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


async def deliver_waitlist_confirmation(open_session, signup_id: str, lang) -> None:
    """Confirm the stored row on a fresh session, close it, then send.

    Runs after the response. The request session is not used, and this session
    is closed before Resend is called.
    """
    try:
        session, close = open_session()
        try:
            row = session.get(WaitlistSignup, signup_id)
            email = row.email if row is not None else None
        finally:
            close()
    except Exception as exc:
        logger.warning("Waitlist confirmation was not sent (%s)", type(exc).__name__)
        return
    if not email:
        return
    await send_waitlist_confirmation(email, lang, signup_id)


async def _post_confirmation(api_key: str, email: str, signup_id: str, message: Confirmation):
    async with httpx.AsyncClient(timeout=httpx.Timeout(DEADLINE_SECONDS)) as client:
        return await client.post(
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


async def send_waitlist_confirmation(email: str, lang, signup_id: str) -> None:
    """Send one message. Never raises; a failure does not change the signup."""
    api_key = get_settings().resend_api_key.strip()
    if not api_key:
        return
    message = confirmation_for(lang)
    try:
        response = await asyncio.wait_for(
            _post_confirmation(api_key, email, signup_id, message),
            DEADLINE_SECONDS,
        )
    except Exception as exc:
        logger.warning("Waitlist confirmation was not sent (%s)", type(exc).__name__)
        return
    if response.status_code >= 400:
        logger.warning(
            "Waitlist confirmation was not accepted (HTTP %s)",
            response.status_code,
        )
