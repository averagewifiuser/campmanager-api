"""The text and email a camper gets when a payment is recorded."""

from typing import Tuple

from flask import current_app

from app.integrations.mailer import mailer
from app.integrations.qr_service import qr_service
from app.integrations.sms import sms
from app.integrations.threading_utils import (
    send_email_threaded,
    send_sms_threaded,
    threaded_service,
)

from .models import Registration

SUPPORT_EMAIL = 'support@wedidtech.com'
DATE_FORMAT = '%B %d, %Y'


def notify_payment(camper: Registration, amount: float) -> None:
    """Tell a camper their payment arrived. A failed message never undoes the payment."""
    try:
        balance = camper.get_outstanding_balance()
        if camper.phone_number:
            threaded_service.execute_in_thread(
                send_sms_threaded, sms, camper.phone_number, _text(camper, amount, balance)
            )
        if camper.email:
            subject, body, is_html = _email(camper, amount, balance)
            threaded_service.execute_in_thread(
                send_email_threaded, mailer, [camper.email], subject, body, None, is_html
            )
    except Exception as error:
        current_app.logger.error(f"Payment message failed for registration {camper.id}: {error}")


def _text(camper: Registration, amount: float, balance: float) -> str:
    name, camp = _name(camper), camper.camp.name
    if balance <= 0:
        return (
            f"Hi {name}! Payment complete for {camp}. We received GHS {amount:.2f} and you are "
            f"fully paid. Camper code: {camper.camper_code}. See you at camp!"
        )
    return (
        f"Hi {name}! We received GHS {amount:.2f} for {camp}. "
        f"You still owe GHS {balance:.2f}. See you at camp!"
    )


def _email(camper: Registration, amount: float, balance: float) -> Tuple[str, str, bool]:
    """Subject, body, and whether the body is HTML."""
    camp = camper.camp
    if balance <= 0:
        body = mailer.generate_email_text('qr-code-email.html', {
            'camp_name': camp.name,
            'camper_name': _name(camper),
            'camper_code': camper.camper_code,
            'total_amount': f'{float(camper.total_amount):.2f}',
            'camp_start_date': camp.start_date.strftime(DATE_FORMAT),
            'camp_end_date': camp.end_date.strftime(DATE_FORMAT),
            'camp_location': camp.location,
            'qr_code_html': qr_service.generate_camper_qr_code(
                str(camper.id), camper.camper_code, 'html'
            ),
            'support_email': SUPPORT_EMAIL,
        })
        return f'Payment complete and your QR code - {camp.name}', body, True
    body = (
        f"Dear {_name(camper)},\n\n"
        f"We received your payment of GHS {amount:.2f} for {camp.name}.\n\n"
        f"Still to pay: GHS {balance:.2f}\n"
        f"Camper code: {camper.camper_code}\n\n"
        "See you at camp!\nThe camp team\n"
    )
    return f'Payment received - {camp.name}', body, False


def _name(camper: Registration) -> str:
    return f'{camper.surname} {camper.last_name}'
