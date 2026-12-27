"""The numbers on a camp's first page."""

from datetime import date
from typing import Any, Dict

from sqlalchemy import func

from app.extensions import db

from .meals import meal_list
from .models import Camp, Payment, Registration, Room, RoomAllocation, paid_by
from .people import camper_rows
from .people_models import WaitlistEntry
from .program import list_sessions
from .sign_up import places_left

NEWEST = 5


def camp_overview(camp: Camp, shows_money: bool) -> Dict[str, Any]:
    """Where the camp stands. Money is left out for people whose job does not include it."""
    registered = Registration.query.filter_by(camp_id=camp.id, status=Registration.REGISTERED)
    count = registered.count()
    newest = registered.order_by(Registration.registration_date.desc()).limit(NEWEST).all()
    # Before and after the camp there is no "today", so show its first day
    today = date.today()
    day = (today if camp.start_date <= today <= camp.end_date else camp.start_date).isoformat()
    return {
        'capacity': camp.capacity,
        'places_left': max(places_left(camp), 0),
        'registered': count,
        'checked_in': registered.filter(Registration.has_checked_in.is_(True)).count(),
        'pending': Registration.query.filter_by(camp_id=camp.id, status=Registration.PENDING).count(),
        'waiting': WaitlistEntry.query.filter_by(camp_id=camp.id, status=WaitlistEntry.WAITING).count(),
        'churches': registered.with_entities(Registration.church_id).distinct().count(),
        'without_room': count - _with_room(camp.id),
        'beds': _beds(camp.id),
        'day': day,
        'meals': [meal for meal in meal_list(camp.id) if meal['date'] == day],
        'sessions': [one for one in list_sessions(camp.id) if one['starts_at'].startswith(day)],
        'newest': camper_rows(newest),
        'money': _money(registered, camp.id) if shows_money else None,
    }


def _with_room(camp_id: str) -> int:
    return RoomAllocation.query.join(
        Registration, Registration.id == RoomAllocation.registration_id
    ).filter(
        RoomAllocation.camp_id == camp_id,
        RoomAllocation.is_active.is_(True),
        Registration.status == Registration.REGISTERED,
    ).count()


def _beds(camp_id: str) -> int:
    beds = db.session.query(func.sum(Room.room_capacity + Room.extra_beds)).filter(
        Room.camp_id == camp_id, Room.is_damaged.is_(False)
    ).scalar()
    return int(beds or 0)


def _money(registered, camp_id: str) -> Dict[str, Any]:
    owed = dict(registered.with_entities(Registration.id, Registration.total_amount).all())
    paid = paid_by(owed)
    balances = [round(float(amount) - paid[camper_id], 2) for camper_id, amount in owed.items()]
    owing = [balance for balance in balances if balance > 0]
    received = db.session.query(func.sum(Payment.amount)).filter_by(
        camp_id=camp_id, is_void=False
    ).scalar()
    return {
        'expected': float(sum(owed.values())),
        'received': float(received or 0),
        'owing': round(sum(owing), 2),
        'campers_owing': len(owing),
    }
