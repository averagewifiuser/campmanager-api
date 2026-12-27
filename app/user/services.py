"""Signing in, and what people may change about their own account."""

from datetime import timedelta
from typing import Any, Dict, Optional

from flask_jwt_extended import create_access_token, create_refresh_token

from app._shared.api_errors import ConflictError, ValidationError
from app._shared.one_time_code import CODE_MINUTES, issue_code, use_code, utc_now
from app._shared.phone import normalise_phone
from app.extensions import db
from app.integrations.messages import send_email, send_text
from app.organisation.access import account_view
from app.organisation.team import find_person

from .models import User

ACCESS_LIFETIME = timedelta(hours=24)
REFRESH_LIFETIME = timedelta(days=30)


def sign_in_with_password(email: str, password: str) -> Optional[User]:
    """The account for a right email and password, or None."""
    user = User.query.filter_by(email=email.strip().lower()).first()
    return user if user and user.check_password(password) else None


def send_sign_in_code(contact: str) -> None:
    """Send a code to someone who can sign in. Stays silent about anyone else."""
    user = find_person(contact)
    if user is None or not user.memberships:
        return
    code = issue_code(user)
    if code is None:
        return
    text = f'Your CampManager sign-in code is {code}. It works once, for {CODE_MINUTES} minutes. Do not share it.'
    if '@' in contact:
        send_email(user.email, 'Your sign-in code', text)
    else:
        send_text(user.memberships[0].organisation, user.phone, text)


def sign_in_with_code(contact: str, code: str) -> User:
    """The account for a right code; raises ValueError otherwise."""
    return use_code(find_person(contact), code)


def start_session(user: User) -> Dict[str, Any]:
    """Tokens for a person who has just proved who they are."""
    user.last_sign_in_at = utc_now()
    db.session.commit()
    return {
        'access_token': access_token_for(user),
        'refresh_token': create_refresh_token(identity=user.id, expires_delta=REFRESH_LIFETIME),
        'expires_in': int(ACCESS_LIFETIME.total_seconds()),
        'user': account_view(user),
    }


def access_token_for(user: User) -> str:
    return create_access_token(identity=user.id, expires_delta=ACCESS_LIFETIME)


def update_account(user: User, data: Dict[str, Any]) -> User:
    if 'email' in data:
        user.email = _free_contact(user, 'email', (data['email'] or '').strip().lower() or None)
    if 'phone' in data:
        phone = normalise_phone(data['phone'])
        if data['phone'] and phone is None:
            raise ValidationError('Enter a full phone number')
        user.phone = _free_contact(user, 'phone', phone)
    if not (user.email or user.phone):
        raise ValidationError('Keep a phone number or an email, so you can sign in')
    if 'full_name' in data:
        user.full_name = data['full_name'].strip()
    db.session.commit()
    return user


def change_password(user: User, new_password: str, current_password: Optional[str] = None) -> None:
    """Set a password. Someone who already has one must type it."""
    if user.password_hash:
        if not user.check_password(current_password or ''):
            raise ValidationError('Your current password is not right')
        if user.check_password(new_password):
            raise ValidationError('Choose a password different from the current one')
    user.set_password(new_password)
    db.session.commit()


def _free_contact(user: User, field: str, value: Optional[str]) -> Optional[str]:
    if value:
        owner = User.query.filter(getattr(User, field) == value, User.id != user.id).first()
        if owner:
            raise ConflictError(f'Someone else already uses that {field}')
    return value
