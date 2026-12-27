"""Texts and emails, sent in the background in the organisation's name."""

from typing import Optional

from .mailer import mailer
from .sms import SMS
from .threading_utils import send_email_threaded, send_sms_threaded, threaded_service


def send_text(organisation, phone: Optional[str], text: str) -> None:
    """Text someone. Does nothing without a number."""
    if phone:
        threaded_service.execute_in_thread(
            send_sms_threaded, SMS(organisation.sms_sender), phone, text
        )


def send_email(address: Optional[str], subject: str, body: str, is_html: bool = False) -> None:
    """Email someone. Does nothing without an address."""
    if address:
        threaded_service.execute_in_thread(
            send_email_threaded, mailer, [address], subject, body, None, is_html
        )
