"""A lasting record of who changed money, access or a camper's arrival, and why."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from flask import g
from sqlalchemy import JSON, String

from app._shared.models import BaseModel
from app.extensions import db

RECENT_LIMIT = 200


class AuditEntry(BaseModel):
    __tablename__ = 'audit_entries'

    camp_id = db.Column(String(36), db.ForeignKey('camps.id', ondelete='SET NULL'), index=True)
    organisation_id = db.Column(String(36), db.ForeignKey('organisations.id'))
    user_id = db.Column(String(36), db.ForeignKey('users.id'))
    action = db.Column(String(50), nullable=False)
    subject_type = db.Column(String(50), nullable=False)
    subject_id = db.Column(String(36), nullable=False, index=True)
    reason = db.Column(db.Text)
    before = db.Column(JSON)
    after = db.Column(JSON)

    user = db.relationship('User', lazy='joined')

    def to_dict(self, for_api=False):
        return {
            'id': self.id,
            'action': self.action,
            'subject_type': self.subject_type,
            'subject_id': self.subject_id,
            'reason': self.reason,
            'before': self.before,
            'after': self.after,
            'by': self.user.full_name if self.user else None,
            'at': self.created_at.isoformat(),
        }


def record_change(
    action: str,
    subject: Any,
    camp_id: Optional[str] = None,
    reason: Optional[str] = None,
    before: Optional[Dict[str, Any]] = None,
    after: Optional[Dict[str, Any]] = None,
    organisation_id: Optional[str] = None,
) -> None:
    """Add an entry to the current transaction, so it is saved only if the change is."""
    user = getattr(g, 'current_user', None)
    db.session.add(AuditEntry(
        camp_id=camp_id or getattr(subject, 'camp_id', None),
        organisation_id=organisation_id,
        user_id=user.id if user else None,
        action=action,
        subject_type=type(subject).__name__,
        subject_id=subject.id,
        reason=reason,
        before=_plain(before),
        after=_plain(after),
    ))


def camp_history(camp_id: str) -> List[Dict[str, Any]]:
    """The latest changes in a camp, newest first."""
    return _latest(camp_id=camp_id)


def organisation_history(organisation_id: str) -> List[Dict[str, Any]]:
    """The latest changes to settings, people and churches, newest first."""
    return _latest(organisation_id=organisation_id)


def _latest(**where: str) -> List[Dict[str, Any]]:
    entries = AuditEntry.query.filter_by(**where).order_by(
        AuditEntry.created_at.desc()
    ).limit(RECENT_LIMIT)
    return [entry.to_dict() for entry in entries]


def _plain(values: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """JSON columns cannot hold decimals or dates."""
    if values is None:
        return None
    return {key: _plain_value(value) for key, value in values.items()}


def _plain_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value
