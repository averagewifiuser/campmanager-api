"""
How a camper proves who they are.

A camper has no password. They type their camper code, we text a one-time code to the phone
already on their registration, and the right answer opens that one registration.
"""

from datetime import date, timedelta
from typing import Any, Dict, Optional, Tuple

from flask_jwt_extended import create_access_token

from app._shared.access import CAMPER_TOKEN
from app._shared.one_time_code import issue_code, use_code

from .models import Camp, Registration
from .people import camper_rows
from .program import list_sessions

SESSION_LENGTH = timedelta(hours=2)


def find_by_camper_code(camper_code: str, camp_id: Optional[str] = None) -> Optional[Registration]:
    """
    The registration a camper code means today.

    Older camps can share a code, so a camp that has not ended wins, then the latest camp.
    """
    query = Registration.query.join(Camp, Camp.id == Registration.camp_id).filter(
        Registration.camper_code == camper_code.strip().upper()
    )
    if camp_id:
        query = query.filter(Registration.camp_id == camp_id)
    matches = query.all()
    today = date.today()
    return max(
        matches,
        key=lambda reg: (reg.camp.end_date >= today, reg.camp.start_date),
        default=None,
    )


def start_code(camper_code: str, camp_id: Optional[str] = None) -> Optional[Tuple[Registration, str]]:
    """Make a new one-time code. None when nothing should be sent."""
    registration = find_by_camper_code(camper_code, camp_id)
    code = issue_code(registration) if registration else None
    return (registration, code) if code else None


def check_code(camper_code: str, code: str, camp_id: Optional[str] = None) -> Registration:
    """Return the camper's registration for a right code; raise ValueError otherwise."""
    return use_code(find_by_camper_code(camper_code, camp_id), code)


def camper_token(registration: Registration) -> str:
    """A token that opens this one registration and nothing else."""
    return create_access_token(
        identity=str(registration.id),
        additional_claims={'kind': CAMPER_TOKEN},
        expires_delta=SESSION_LENGTH,
    )


def camper_view(registration: Registration) -> Dict[str, Any]:
    """What a camper sees about themselves. Leaves out who on staff took each payment."""
    camp = registration.camp
    record = registration.to_dict(include_payments=True)
    record['payments'] = [_payment_view(payment) for payment in registration.payments]
    record['church'] = registration.church.to_dict()
    record['category_name'] = registration.category.name
    record['room'] = camper_rows([registration])[0]['room']
    record['program'] = list_sessions(camp.id)
    record['camp'] = {
        'id': camp.id,
        'name': camp.name,
        'organisation': camp.organisation.brand(),
        'location': camp.location,
        'start_date': camp.start_date.isoformat(),
        'end_date': camp.end_date.isoformat(),
    }
    return record


def _payment_view(payment) -> Dict[str, Any]:
    return {
        'id': payment.id,
        'amount': float(payment.amount),
        'payment_date': payment.payment_date.isoformat(),
        'payment_channel': payment.payment_channel,
        'payment_reference': payment.payment_reference,
    }
