from sqlalchemy import String, UniqueConstraint

from app._shared.models import BaseModel
from app.extensions import db

DEFAULT_COLOUR = '#1F4E8C'
DEFAULT_SMS_SENDER = 'NBC2025'

MANAGER = 'manager'
VOLUNTEER = 'volunteer'


class Organisation(BaseModel):
    """A church, school or group that runs camps. Every camp belongs to one."""
    __tablename__ = 'organisations'

    name = db.Column(String(255), nullable=False)
    colour = db.Column(String(7), nullable=False, default=DEFAULT_COLOUR, server_default=DEFAULT_COLOUR)
    logo = db.deferred(db.Column(db.LargeBinary))
    logo_type = db.Column(String(20))
    sms_sender = db.Column(
        String(11), nullable=False, default=DEFAULT_SMS_SENDER, server_default=DEFAULT_SMS_SENDER
    )
    reply_to_email = db.Column(String(255))

    camps = db.relationship('Camp', back_populates='organisation', lazy='select')

    def brand(self):
        """What anyone may see: the name, colour and logo on public pages"""
        version = int(self.updated_at.timestamp())
        return {
            'id': self.id,
            'name': self.name,
            'colour': self.colour,
            'logo_url': f'/organisations/{self.id}/logo?v={version}' if self.logo_type else None,
        }

    def to_dict(self, for_api=False):
        return {
            **self.brand(),
            'sms_sender': self.sms_sender,
            'reply_to_email': self.reply_to_email,
        }


class Membership(BaseModel):
    """A person's place in an organisation. Managers run all of it; volunteers get camps one by one."""
    __tablename__ = 'memberships'
    __table_args__ = (UniqueConstraint('user_id', 'organisation_id', name='one_membership_per_person'),)

    user_id = db.Column(String(36), db.ForeignKey('users.id'), nullable=False)
    organisation_id = db.Column(String(36), db.ForeignKey('organisations.id'), nullable=False, index=True)
    role = db.Column(String(20), nullable=False, default=VOLUNTEER)

    user = db.relationship('User', backref='memberships')
    organisation = db.relationship('Organisation', backref='memberships')

    @property
    def is_manager(self):
        return self.role == MANAGER
