"""
Six-digit codes sent to a phone or email.

The same rules hold for campers and staff: the code is stored hashed, works once, lasts ten
minutes, stops after five wrong tries, and a new one is sent at most once a minute.
"""

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from flask import current_app

from app.extensions import db

CODE_DIGITS = 6
CODE_LIFETIME = timedelta(minutes=10)
CODE_MINUTES = int(CODE_LIFETIME.total_seconds() // 60)
RESEND_WAIT = timedelta(seconds=60)
MAX_WRONG_TRIES = 5

WRONG_CODE_MESSAGE = 'That code is wrong or has expired. Ask for a new one.'


class HasOneTimeCode:
    """The columns a record needs to be opened with a code."""
    otp_hash = db.Column(db.String(64))
    otp_sent_at = db.Column(db.DateTime)
    otp_expires_at = db.Column(db.DateTime)
    otp_attempts = db.Column(db.Integer, default=0, nullable=False, server_default='0')


def issue_code(record) -> Optional[str]:
    """Make a new code for this record. None when one was sent less than a minute ago."""
    now = utc_now()
    if record.otp_sent_at and now - record.otp_sent_at < RESEND_WAIT:
        return None
    code = ''.join(secrets.choice('0123456789') for _ in range(CODE_DIGITS))
    record.otp_hash = _hash(record.id, code)
    record.otp_sent_at = now
    record.otp_expires_at = now + CODE_LIFETIME
    record.otp_attempts = 0
    db.session.commit()
    return code


def use_code(found, code: str):
    """Return the record, locked and refreshed, for a right code; raise ValueError otherwise."""
    if found is None:
        raise ValueError(WRONG_CODE_MESSAGE)
    # Lock the row so parallel guesses cannot share one try.
    model = type(found)
    record = model.query.filter_by(id=found.id).populate_existing().with_for_update().one()
    if not _is_live(record):
        db.session.rollback()
        raise ValueError(WRONG_CODE_MESSAGE)
    if not hmac.compare_digest(record.otp_hash, _hash(record.id, code.strip())):
        record.otp_attempts += 1
        db.session.commit()
        raise ValueError(WRONG_CODE_MESSAGE)
    record.otp_hash = None
    record.otp_expires_at = None
    db.session.commit()
    return record


def utc_now() -> datetime:
    """UTC without a zone, the way date columns are stored."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _is_live(record) -> bool:
    return bool(
        record.otp_hash
        and record.otp_expires_at > utc_now()
        and record.otp_attempts < MAX_WRONG_TRIES
    )


def _hash(record_id: str, code: str) -> str:
    key = current_app.config['SECRET_KEY'].encode()
    return hmac.new(key, f'{record_id}:{code}'.encode(), hashlib.sha256).hexdigest()
