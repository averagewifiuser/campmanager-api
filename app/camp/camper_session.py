"""
How a camper proves who they are.

A camper has no password. They type their camper code, we text a one-time code to the phone
already on their registration, and the right answer opens that one registration.
"""

import hashlib
import hmac
import secrets
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple

from flask import current_app
from flask_jwt_extended import create_access_token

from app._shared.access import CAMPER_TOKEN
from app.extensions import db

from .models import Camp, Registration

CODE_DIGITS = 6
CODE_LIFETIME = timedelta(minutes=10)
RESEND_WAIT = timedelta(seconds=60)
MAX_WRONG_TRIES = 5
SESSION_LENGTH = timedelta(hours=2)

WRONG_CODE_MESSAGE = 'That code is wrong or has expired. Ask for a new one.'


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
    now = _now()
    if registration is None or _sent_recently(registration, now):
        return None
    code = ''.join(secrets.choice('0123456789') for _ in range(CODE_DIGITS))
    registration.otp_hash = _hash(registration.id, code)
    registration.otp_sent_at = now
    registration.otp_expires_at = now + CODE_LIFETIME
    registration.otp_attempts = 0
    db.session.commit()
    return registration, code


def check_code(camper_code: str, code: str, camp_id: Optional[str] = None) -> Registration:
    """Return the camper's registration for a right code; raise ValueError otherwise."""
    found = find_by_camper_code(camper_code, camp_id)
    if found is None:
        raise ValueError(WRONG_CODE_MESSAGE)
    # Lock the row so parallel guesses cannot share one try.
    registration = Registration.query.filter_by(id=found.id).populate_existing().with_for_update().one()
    if not _code_is_live(registration):
        db.session.rollback()
        raise ValueError(WRONG_CODE_MESSAGE)
    if not hmac.compare_digest(registration.otp_hash, _hash(registration.id, code.strip())):
        registration.otp_attempts += 1
        db.session.commit()
        raise ValueError(WRONG_CODE_MESSAGE)
    registration.otp_hash = None
    registration.otp_expires_at = None
    db.session.commit()
    return registration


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
    record['camp'] = {
        'id': camp.id,
        'name': camp.name,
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


def _code_is_live(registration: Registration) -> bool:
    return bool(
        registration.otp_hash
        and registration.otp_expires_at > _now()
        and registration.otp_attempts < MAX_WRONG_TRIES
    )


def _sent_recently(registration: Registration, now: datetime) -> bool:
    return bool(registration.otp_sent_at and now - registration.otp_sent_at < RESEND_WAIT)


def _hash(registration_id: str, code: str) -> str:
    key = current_app.config['SECRET_KEY'].encode()
    return hmac.new(key, f'{registration_id}:{code}'.encode(), hashlib.sha256).hexdigest()


def _now() -> datetime:
    """UTC without a zone, the way these columns are stored."""
    return datetime.now(timezone.utc).replace(tzinfo=None)
