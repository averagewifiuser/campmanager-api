"""Groups that sign up together, the waitlist, and the camp program."""

from sqlalchemy import String

from app._shared.models import BaseModel
from app._shared.one_time_code import utc_now
from app.extensions import db


class RegistrationGroup(BaseModel):
    """A family or church that signed up in one go, with one person paying."""
    __tablename__ = 'registration_groups'

    camp_id = db.Column(String(36), db.ForeignKey('camps.id'), nullable=False, index=True)
    name = db.Column(String(255), nullable=False)
    payer_name = db.Column(String(255), nullable=False)
    payer_phone = db.Column(String(20), nullable=False)

    members = db.relationship('Registration', backref='group', order_by='Registration.registration_date')


class WaitlistEntry(BaseModel):
    """Someone hoping for a place in a full camp."""
    __tablename__ = 'waitlist_entries'

    WAITING, OFFERED, JOINED = 'waiting', 'offered', 'joined'

    camp_id = db.Column(String(36), db.ForeignKey('camps.id'), nullable=False, index=True)
    link_id = db.Column(String(36), db.ForeignKey('registration_links.id'))
    name = db.Column(String(255), nullable=False)
    phone = db.Column(String(20), nullable=False)
    status = db.Column(String(20), nullable=False, default=WAITING)
    offer_token = db.Column(String(64), unique=True)
    offer_expires_at = db.Column(db.DateTime)

    camp = db.relationship('Camp')
    link = db.relationship('RegistrationLink')

    @property
    def offer_is_open(self):
        return self.status == self.OFFERED and self.offer_expires_at > utc_now()

    def to_dict(self, for_api=False):
        expired = self.status == self.OFFERED and not self.offer_is_open
        return {
            'id': self.id,
            'name': self.name,
            'phone': self.phone,
            'status': 'expired' if expired else self.status,
            'link_name': self.link.name if self.link else None,
            'joined_list_at': self.created_at.isoformat(),
            'offer_expires_at': self.offer_expires_at.isoformat() if self.offer_expires_at else None,
        }


class ProgramSession(BaseModel):
    """One item in the camp program."""
    __tablename__ = 'program_sessions'

    camp_id = db.Column(String(36), db.ForeignKey('camps.id'), nullable=False, index=True)
    title = db.Column(String(255), nullable=False)
    venue = db.Column(String(255))
    kind = db.Column(String(20), nullable=False)
    audience = db.Column(String(255))
    notes = db.Column(db.Text)
    # Local time at camp, exactly as typed
    starts_at = db.Column(db.DateTime, nullable=False)
    ends_at = db.Column(db.DateTime, nullable=False)

    def to_dict(self, for_api=False):
        return {
            'id': self.id,
            'title': self.title,
            'venue': self.venue,
            'kind': self.kind,
            'audience': self.audience,
            'notes': self.notes,
            'starts_at': self.starts_at.isoformat(),
            'ends_at': self.ends_at.isoformat(),
        }
