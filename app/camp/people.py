"""Finding campers, and changing where they stand: approved, cancelled, moved."""

import secrets
from datetime import timedelta
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import func

from app._shared.api_errors import ConflictError, NotFoundError, ValidationError
from app._shared.one_time_code import utc_now
from app._shared.paging import Page
from app._shared.phone import normalise_phone
from app.extensions import db
from app.organisation.churches import require_choice
from app.user.models import User

from . import sign_up_messages
from .audit import record_change
from .camper_lookup import camper_from_text
from .models import (
    Camp,
    Category,
    Church,
    CustomField,
    Registration,
    RoomAllocation,
    paid_by,
    price_for,
)
from .people_models import RegistrationGroup, WaitlistEntry
from .sign_up import places_left

# --- Finding --------------------------------------------------------------------------

def find_campers(camp_id: str, filters: Dict[str, Any], page: Page) -> Dict[str, Any]:
    """One page of campers, newest first unless another order is asked for."""
    order = filters.pop('sort', None)
    query = _filtered(camp_id, filters)
    if order == 'church':
        query = query.join(Church, Church.id == Registration.church_id).order_by(Church.name, Church.id, *_by_name())
    elif order == 'name':
        query = query.order_by(*_by_name())
    else:
        query = query.order_by(Registration.registration_date.desc(), Registration.id)
    return page.of(query, camper_rows)


def _by_name():
    """Family name first, as a printed list would be."""
    return func.lower(Registration.last_name), func.lower(Registration.surname), Registration.id


def with_registered_counts(camps: Iterable[Camp]) -> List[Dict[str, Any]]:
    """Camps with how many campers each one has, using one query for all of them."""
    views = [camp.to_dict() for camp in camps]
    counts = dict(db.session.query(Registration.camp_id, func.count()).filter(
        Registration.camp_id.in_([view['id'] for view in views]),
        Registration.status == Registration.REGISTERED,
    ).group_by(Registration.camp_id).all())
    return [{**view, 'registered': counts.get(view['id'], 0)} for view in views]


def _filtered(camp_id: str, filters: Dict[str, Any]):
    query = Registration.query.filter_by(camp_id=camp_id)
    query = query.filter(Registration.status == filters.get('status', Registration.REGISTERED))
    for name in ('church_id', 'category_id', 'group_id', 'sex'):
        if filters.get(name):
            query = query.filter(getattr(Registration, name) == filters[name])
    if filters.get('checked_in') is not None:
        query = query.filter(Registration.has_checked_in.is_(filters['checked_in']))
    if filters.get('payment'):
        still_owes = Registration.id.in_(_owing(query))
        query = query.filter(still_owes if filters['payment'] == 'owing' else ~still_owes)
    if filters.get('has_room') is not None:
        has_room = _active_rooms().filter(RoomAllocation.registration_id == Registration.id).exists()
        query = query.filter(has_room if filters['has_room'] else ~has_room)
    if filters.get('q'):
        query = query.filter(_matches(filters['q']))
    return query


def _owing(query) -> List[str]:
    """Worked out from the payments themselves, so it always agrees with the balance shown."""
    owed = dict(query.with_entities(Registration.id, Registration.total_amount).all())
    paid = paid_by(owed)
    return [camper_id for camper_id, amount in owed.items() if round(float(amount) - paid[camper_id], 2) > 0]


def _matches(text: str):
    """Name in any order, camper code or phone."""
    name = func.lower(func.concat(
        Registration.surname, ' ', func.coalesce(Registration.middle_name, ''), ' ', Registration.last_name
    ))
    words = [name.contains(word, autoescape=True) for word in text.lower().split()]
    ways = [db.and_(*words), Registration.camper_code == text.strip().upper()]
    digits = ''.join(filter(str.isdigit, normalise_phone(text) or text))
    if len(digits) >= 4:
        ways.append(Registration.phone_number.contains(digits.lstrip('0')))
    return db.or_(*ways)


def _active_rooms():
    return RoomAllocation.query.filter(RoomAllocation.is_active.is_(True))


def camper_rows(campers: List[Registration]) -> List[Dict[str, Any]]:
    """Campers with their church, balance and room, using one query for each."""
    ids = [camper.id for camper in campers]
    paid = paid_by(ids)
    rooms = {
        allocation.registration_id: allocation.room.full_name
        for allocation in _active_rooms().filter(RoomAllocation.registration_id.in_(ids)).options(
            db.joinedload(RoomAllocation.room)
        )
    }
    churches = _names(Church, {camper.church_id for camper in campers})
    categories = _names(Category, {camper.category_id for camper in campers})
    return [{
        **camper.to_dict(),
        'total_amount': float(camper.total_amount),
        'registration_date': camper.registration_date.isoformat(),
        'total_payments': round(paid[camper.id], 2),
        'outstanding_balance': round(float(camper.total_amount) - paid[camper.id], 2),
        'church_name': churches.get(camper.church_id),
        'category_name': categories.get(camper.category_id),
        'room': rooms.get(camper.id),
    } for camper in campers]


def camper_detail(camper: Registration) -> Dict[str, Any]:
    """Everything staff see on one camper's page."""
    link = camper.registration_link
    arrived_with = db.session.get(User, camper.checked_in_by) if camper.checked_in_by else None
    return {
        **camper_rows([camper])[0],
        'group_name': camper.group.name if camper.group else None,
        'link_name': link.name if link else None,
        'checked_in_by_name': arrived_with.full_name if arrived_with else None,
        'answers': _answers(camper),
    }


def _answers(camper: Registration) -> List[Dict[str, Any]]:
    given = camper.custom_field_responses or {}
    questions = CustomField.query.filter_by(camp_id=camper.camp_id).order_by(CustomField.order)
    return [
        {'question': question.field_name, 'answer': given[question.id]}
        for question in questions if given.get(question.id) not in (None, '', [])
    ]


def _names(model, ids: Iterable[str]) -> Dict[str, str]:
    return dict(db.session.query(model.id, model.name).filter(model.id.in_(ids)).all())


def find_at_desk(camp_id: str, filters: Dict[str, Any], page: Page) -> Dict[str, Any]:
    """Campers matching a scan, a code, a name or a phone. A scan or code gives exactly one."""
    text = filters['q']
    everyone = Registration.query.filter_by(camp_id=camp_id)
    exact = camper_from_text(text, [camp_id])
    if exact:
        return page.of(everyone.filter_by(id=exact.id), camper_rows)
    if text.strip().startswith('{') or '://' in text:
        return page.of(everyone.filter(db.false()), camper_rows)
    query = everyone.filter(Registration.status != Registration.CANCELLED, _matches(text))
    if filters.get('church_id'):
        query = query.filter_by(church_id=filters['church_id'])
    return page.of(query.order_by(Registration.has_checked_in, *_by_name()), camper_rows)


def list_groups(camp_id: str, filters: Dict[str, Any], page: Page) -> Dict[str, Any]:
    """Groups, newest first. Found by their name, their payer or anyone in them."""
    query = RegistrationGroup.query.filter_by(camp_id=camp_id)
    members = Registration.query.filter(
        Registration.camp_id == camp_id, Registration.group_id.isnot(None), Registration.status != Registration.CANCELLED
    )
    if filters.get('q'):
        text = filters['q']
        query = query.filter(db.or_(
            RegistrationGroup.name.icontains(text, autoescape=True),
            RegistrationGroup.payer_name.icontains(text, autoescape=True),
            RegistrationGroup.id.in_(members.filter(_matches(text)).with_entities(Registration.group_id)),
        ))
    if filters.get('payment') == 'owing':
        still_owes = members.filter(Registration.id.in_(_owing(members)))
        query = query.filter(RegistrationGroup.id.in_(still_owes.with_entities(Registration.group_id)))
    return page.of(query.order_by(RegistrationGroup.created_at.desc(), RegistrationGroup.id),
                   lambda groups: [_group_view(group) for group in groups])


def _group_view(group: RegistrationGroup) -> Dict[str, Any]:
    members = camper_rows([one for one in group.members if one.status != Registration.CANCELLED])
    return {
        'id': group.id,
        'name': group.name,
        'payer_name': group.payer_name,
        'payer_phone': group.payer_phone,
        'members': members,
        'total_amount': sum(member['total_amount'] for member in members),
        'outstanding_balance': round(sum(max(member['outstanding_balance'], 0) for member in members), 2),
    }


# --- Changing -------------------------------------------------------------------------

def edit_camper(camper: Registration, data: Dict[str, Any]) -> Registration:
    """Correct someone's details. Moving them to another category changes what they owe."""
    church_id, category_id = data.get('church_id'), data.get('category_id')
    if church_id and church_id != camper.church_id:
        require_choice(camper.camp.organisation_id, church_id)
    if category_id and category_id != camper.category_id:
        _change_category(camper, category_id)
    for name, value in data.items():
        setattr(camper, name, value.strip() if isinstance(value, str) else value)
    db.session.commit()
    return camper


def _change_category(camper: Registration, category_id: str) -> None:
    category = Category.query.filter_by(id=category_id, camp_id=camper.camp_id).first()
    if category is None:
        raise ValidationError('Choose a category from the list')
    before = {'category': camper.category.name, 'total_amount': camper.total_amount}
    camper.total_amount = price_for(camper.camp, category, camper.registration_link)
    record_change('camper.category', camper, before=before,
                  after={'category': category.name, 'total_amount': camper.total_amount})


def approve(camper: Registration) -> Registration:
    if camper.status != Registration.PENDING:
        raise ConflictError('This registration is not waiting for approval')
    camper.status = Registration.REGISTERED
    record_change('camper.approve', camper)
    db.session.commit()
    sign_up_messages.approved(camper)
    return camper


def cancel(camper: Registration, reason: Optional[str]) -> Registration:
    """Give up someone's place and bed. Their record and payments stay."""
    if camper.status == Registration.CANCELLED:
        raise ConflictError('This registration is already cancelled')
    camper.status = Registration.CANCELLED
    camper.has_checked_in = False
    camper.checked_in_at = camper.checked_in_by = None
    for allocation in _active_rooms().filter(RoomAllocation.registration_id == camper.id):
        allocation.is_active = False
    _count_link_use(camper, -1)
    record_change('camper.cancel', camper, reason=reason)
    db.session.commit()
    sign_up_messages.cancelled(camper)
    return camper


def restore(camper: Registration) -> Registration:
    """Bring back a cancelled registration while there is still a place."""
    if camper.status != Registration.CANCELLED:
        raise ConflictError('This registration is not cancelled')
    camp = Camp.query.filter_by(id=camper.camp_id).with_for_update().one()
    if places_left(camp) <= 0:
        raise ConflictError('The camp is full')
    camper.status = Registration.REGISTERED
    _count_link_use(camper, 1)
    record_change('camper.restore', camper)
    db.session.commit()
    return camper


def _count_link_use(camper: Registration, change: int) -> None:
    link = camper.registration_link
    if link:
        link.usage_count = max(link.usage_count + change, 0)


# --- Waitlist -------------------------------------------------------------------------

def list_waitlist(camp_id: str) -> List[Dict[str, Any]]:
    """Who is waiting, first come first."""
    entries = WaitlistEntry.query.filter(
        WaitlistEntry.camp_id == camp_id, WaitlistEntry.status != WaitlistEntry.JOINED
    ).order_by(WaitlistEntry.created_at)
    return [entry.to_dict() for entry in entries]


def offer_place(camp_id: str, entry_id: str) -> Dict[str, Any]:
    """Hold a place for someone on the waitlist and text them the way in."""
    camp = Camp.query.filter_by(id=camp_id).with_for_update().one()
    entry = _entry(camp_id, entry_id)
    if entry.offer_is_open or entry.status == WaitlistEntry.JOINED:
        raise ConflictError('This person has already been offered a place')
    if places_left(camp) <= 0:
        raise ConflictError('No place is free. Cancel a registration or add places in Setup first.')
    entry.status = WaitlistEntry.OFFERED
    entry.offer_token = secrets.token_urlsafe(24)
    entry.offer_expires_at = utc_now() + timedelta(hours=sign_up_messages.OFFER_HOURS)
    record_change('waitlist.offer', entry, after={'name': entry.name})
    db.session.commit()
    sign_up_messages.place_offered(entry)
    return entry.to_dict()


def remove_from_waitlist(camp_id: str, entry_id: str) -> None:
    entry = _entry(camp_id, entry_id)
    record_change('waitlist.remove', entry, before={'name': entry.name, 'phone': entry.phone})
    db.session.delete(entry)
    db.session.commit()


def _entry(camp_id: str, entry_id: str) -> WaitlistEntry:
    entry = WaitlistEntry.query.filter_by(id=entry_id, camp_id=camp_id).first()
    if entry is None:
        raise NotFoundError('That person is not on the waitlist')
    return entry
