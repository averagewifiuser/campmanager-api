"""
Signing up for a camp.

People come in through a "door": a registration link, or the camp's own general form. Both
follow the same rules, and the camp row is locked while places are counted, so a camp can
never be overbooked by two people pressing the button together.
"""

import secrets
import string
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import func

from app._shared.api_errors import APIError, ConflictError, NotFoundError, ValidationError
from app._shared.one_time_code import utc_now
from app._shared.phone import normalise_phone
from app.extensions import db
from app.organisation.churches import list_churches, require_choice

from .models import Camp, Category, CustomField, Registration, RegistrationLink, price_for
from .people_models import RegistrationGroup, WaitlistEntry

OPEN, CLOSED, FULL = 'open', 'closed', 'full'
STATE_MESSAGES = {
    CLOSED: 'Registration for this camp is closed.',
    FULL: 'All the places are taken.',
}
PERSON_FIELDS = (
    'surname', 'middle_name', 'last_name', 'age', 'sex', 'email', 'phone_number',
    'emergency_contact_name', 'emergency_contact_phone', 'church_id', 'category_id',
)


class SignUpClosed(APIError):
    """The camp is closed or full. The code says which, so the app can show the right page."""

    def __init__(self, state: str):
        super().__init__(STATE_MESSAGES[state], code=state.upper(), status_code=409)


@dataclass
class Door:
    """Where someone signs up: a camp, and the link they used if there was one."""
    camp: Camp
    link: Optional[RegistrationLink] = None


def open_door(name: str) -> Door:
    """Find the door behind a link token or a camp ID."""
    link = RegistrationLink.query.filter_by(link_token=name).first()
    if link:
        return Door(link.camp, link)
    camp = Camp.query.filter_by(id=name).first()
    if camp is None:
        raise NotFoundError('That registration link does not exist')
    return Door(camp)


def state_of(door: Door) -> str:
    """Whether people can sign up here now."""
    camp, link = door.camp, door.link
    now = utc_now()
    if not camp.is_active or _naive(camp.registration_deadline) < now:
        return CLOSED
    if link and (not link.is_active or (link.expires_at and _naive(link.expires_at) < now)):
        return CLOSED
    if places_left(camp) <= 0 or _link_places_left(link) == 0:
        return FULL
    return OPEN


def places_left(camp: Camp) -> int:
    """Places nobody holds. Pending sign-ups and open waitlist offers hold one each."""
    taken = Registration.query.filter(
        Registration.camp_id == camp.id, Registration.status != Registration.CANCELLED
    ).count()
    offered = WaitlistEntry.query.filter(
        WaitlistEntry.camp_id == camp.id,
        WaitlistEntry.status == WaitlistEntry.OFFERED,
        WaitlistEntry.offer_expires_at > utc_now(),
    ).count()
    return camp.capacity - taken - offered


def sign_up_form(door: Door, offer: Optional[str] = None) -> Dict[str, Any]:
    """Everything the public form shows, starting with whether it is open."""
    camp, link = door.camp, door.link
    return {
        'state': OPEN if _offer(camp, offer) else state_of(door),
        'camp': {
            'id': camp.id,
            'name': camp.name,
            'location': camp.location,
            'description': camp.description,
            'start_date': camp.start_date.isoformat(),
            'end_date': camp.end_date.isoformat(),
            'registration_deadline': camp.registration_deadline.isoformat(),
        },
        'organisation': camp.organisation.brand(),
        'link': {
            'name': link.name,
            'description': link.form_description,
            'needs_approval': link.requires_approval,
        } if link else None,
        'churches': [church.to_dict() for church in list_churches(camp.organisation_id)],
        'categories': [
            {'id': one.id, 'name': one.name, 'is_default': one.is_default, 'price': str(price_for(camp, one, link))}
            for one in _categories(door)
        ],
        'questions': [question.to_dict() for question in _questions(door)],
    }


def sign_up(door: Door, data: Dict[str, Any]) -> List[Registration]:
    """Register one person or a whole group. Either everyone gets in or nobody does."""
    camp = _lock(door.camp)
    offer = _offer(camp, data.get('offer'))
    people = data['people']
    if offer and len(people) > 1:
        raise ValidationError('A waitlist place is for one person')
    if offer is None:
        _check_room_for(door, len(people))
    group = _new_group(camp, data) if len(people) > 1 else None
    pending = bool(door.link and door.link.requires_approval)
    campers = [_add_camper(door, person, group, pending) for person in people]
    if offer:
        offer.status = WaitlistEntry.JOINED
    db.session.commit()
    return campers


def add_at_desk(camp: Camp, person: Dict[str, Any]) -> Registration:
    """Staff add someone themselves. The deadline does not apply, but the number of places does."""
    camp = _lock(camp)
    if places_left(camp) <= 0:
        raise ConflictError('The camp is full. A manager can add places in Setup.')
    camper = _add_camper(Door(camp), person, None, pending=False)
    db.session.commit()
    return camper


def join_waitlist(door: Door, name: str, phone: str) -> WaitlistEntry:
    """Add someone to the waitlist. Joining twice with one phone keeps the first place in line."""
    if state_of(door) == CLOSED:
        raise SignUpClosed(CLOSED)
    phone = _phone(phone)
    entry = WaitlistEntry.query.filter_by(
        camp_id=door.camp.id, phone=phone, name=name.strip(), status=WaitlistEntry.WAITING
    ).first()
    if entry is None:
        entry = WaitlistEntry(
            camp_id=door.camp.id, link_id=door.link.id if door.link else None,
            name=name.strip(), phone=phone,
        )
        db.session.add(entry)
        db.session.commit()
    return entry


def _check_room_for(door: Door, people: int) -> None:
    state = state_of(door)
    if state != OPEN:
        raise SignUpClosed(state)
    left = places_left(door.camp)
    if door.link and door.link.usage_limit:
        left = min(left, _link_places_left(door.link))
    if people > left:
        raise ConflictError(f'Only {left} {"place is" if left == 1 else "places are"} left')


def _add_camper(door: Door, person: Dict[str, Any], group, pending: bool) -> Registration:
    camp, link = door.camp, door.link
    category = next((one for one in _categories(door) if one.id == person['category_id']), None)
    if category is None:
        raise ValidationError('Choose a category from the list')
    require_choice(camp.organisation_id, person['church_id'])
    answers = person.get('custom_field_responses') or {}
    _check_answers(door, answers)
    _refuse_repeat(camp, person)
    values = {field: _clean(person.get(field)) for field in PERSON_FIELDS}
    price = price_for(camp, category, link)
    camper = Registration(
        **{**values, 'middle_name': values['middle_name'] or ''},
        camp_id=camp.id,
        custom_field_responses=answers,
        total_amount=price,
        has_paid=price == 0,
        registration_link_id=link.id if link else None,
        camper_code=new_camper_code(),
        group=group,
        status=Registration.PENDING if pending else Registration.REGISTERED,
    )
    db.session.add(camper)
    if link:
        link.usage_count += 1
    db.session.flush()
    return camper


def _check_answers(door: Door, answers: Dict[str, Any]) -> None:
    for question in _questions(door):
        if question.is_required and answers.get(question.id) in (None, '', []):
            raise ValidationError(f'Answer the question "{question.field_name}"')


def _refuse_repeat(camp: Camp, person: Dict[str, Any]) -> None:
    """The same name with the same phone is the same person; a family can share a phone."""
    phone = _phone(person['phone_number'])
    same_name = Registration.query.filter(
        Registration.camp_id == camp.id,
        Registration.status != Registration.CANCELLED,
        func.lower(Registration.surname) == person['surname'].strip().lower(),
        func.lower(Registration.last_name) == person['last_name'].strip().lower(),
    )
    if any(normalise_phone(camper.phone_number) == phone for camper in same_name):
        raise ConflictError('Someone with this name and phone number is already registered')


def _new_group(camp: Camp, data: Dict[str, Any]) -> RegistrationGroup:
    if not data.get('payer_name') or not data.get('payer_phone'):
        raise ValidationError('Tell us who is paying, with their phone number')
    group = RegistrationGroup(
        camp_id=camp.id,
        name=(data.get('group_name') or data['payer_name']).strip(),
        payer_name=data['payer_name'].strip(),
        payer_phone=_phone(data['payer_phone']),
    )
    db.session.add(group)
    return group


def _categories(door: Door) -> List[Category]:
    query = Category.query.filter_by(camp_id=door.camp.id)
    if door.link:
        query = query.filter(Category.id.in_(door.link.allowed_categories))
    return query.order_by(Category.name).all()


def _questions(door: Door) -> List[CustomField]:
    """A link can ask only some of the camp's questions."""
    query = CustomField.query.filter_by(camp_id=door.camp.id)
    if door.link and door.link.question_ids is not None:
        query = query.filter(CustomField.id.in_(door.link.question_ids))
    return query.order_by(CustomField.order, CustomField.field_name).all()


def _offer(camp: Camp, token: Optional[str]) -> Optional[WaitlistEntry]:
    """The open waitlist offer behind a token. A used or expired one says so."""
    if not token:
        return None
    entry = WaitlistEntry.query.filter_by(camp_id=camp.id, offer_token=token).first()
    if entry is None or not entry.offer_is_open or not camp.is_active:
        raise ConflictError('This offer has been used or has expired')
    return entry


def _lock(camp: Camp) -> Camp:
    return Camp.query.filter_by(id=camp.id).populate_existing().with_for_update().one()


def _link_places_left(link: Optional[RegistrationLink]) -> Optional[int]:
    """None when the link has no limit of its own."""
    if link is None or not link.usage_limit:
        return None
    return max(link.usage_limit - link.usage_count, 0)


def new_camper_code() -> str:
    """Three letters and three digits, not used by any camper in any camp."""
    while True:
        letters = ''.join(secrets.choice(string.ascii_uppercase) for _ in range(3))
        code = letters + ''.join(secrets.choice(string.digits) for _ in range(3))
        if not Registration.query.filter_by(camper_code=code).first():
            return code


def _phone(text: str) -> str:
    phone = normalise_phone(text)
    if phone is None:
        raise ValidationError('Enter a full phone number')
    return phone


def _clean(value: Any) -> Any:
    return (value.strip() or None) if isinstance(value, str) else value


def _naive(moment: datetime) -> datetime:
    return moment.replace(tzinfo=None)
