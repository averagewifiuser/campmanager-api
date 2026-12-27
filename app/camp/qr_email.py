"""Email a camper their card, with the QR code that identifies them at camp."""

import base64
import binascii

from app._shared.api_errors import ValidationError
from app.integrations.mailer import mailer
from app.integrations.threading_utils import send_email_threaded, threaded_service

from .models import Registration
from .payment_messages import DATE_FORMAT, SUPPORT_EMAIL

PNG_START = b'\x89PNG\r\n\x1a\n'


def send_qr_card(registration: Registration, card_base64: str) -> None:
    """Send the card image to the address on the registration."""
    _check_png(card_base64)
    camp = registration.camp
    file_name = f'qr_{registration.camper_code}.png'
    body = mailer.generate_email_text('qr-code.html', {
        'camp_name': camp.name,
        'camper_name': f'{registration.surname} {registration.last_name}',
        'camper_code': registration.camper_code,
        'camp_start_date': camp.start_date.strftime(DATE_FORMAT),
        'qr_code_cid': file_name,
        'support_email': SUPPORT_EMAIL,
    })
    attachment = {'filename': file_name, 'fileblob': card_base64, 'mimetype': 'image/png'}
    threaded_service.execute_in_thread(
        send_email_threaded, mailer, [registration.email],
        f'Your QR Code - {camp.name}', body, None, True, [attachment],
    )


def _check_png(card_base64: str) -> None:
    """The browser draws the card, so make sure it is a picture before we send it on."""
    try:
        content = base64.b64decode(card_base64, validate=True)
    except (binascii.Error, ValueError):
        content = b''
    if not content.startswith(PNG_START):
        raise ValidationError('The camper card must be a PNG image')
