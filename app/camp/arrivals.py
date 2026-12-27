"""Arriving at camp: one person, or a whole church stepping off a bus."""

from collections import Counter
from typing import Any, Dict, List, Optional

from app._shared.api_errors import ConflictError, NotFoundError
from app._shared.one_time_code import utc_now
from app.extensions import db

from .audit import record_change
from .models import Camp, Church, Registration, RoomAllocation, paid_by


def check_in(camper: Registration, arrived: bool, user) -> Registration:
    """Record that someone arrived, or undo it."""
    if arrived:
        camper.require_registered()
        owes = camper.get_outstanding_balance()
        if _must_pay_first(camper.camp, owes):
            raise ConflictError(f'This camper still owes GHS {owes:.2f}, and this camp checks in paid campers only')
    if camper.has_checked_in != arrived:
        _mark(camper, arrived, user)
        db.session.commit()
    return camper


def check_in_many(camp_id: str, camper_ids: List[str], arrived: bool, user) -> Dict[str, Any]:
    """
    Check in everyone chosen who may be checked in, and say who was left out and why.

    People who are already marked keep the time and name they were first given. "changed" is
    who this call marked, so that undoing it leaves everyone else alone.
    """
    campers = Registration.query.filter(
        Registration.camp_id == camp_id, Registration.id.in_(camper_ids)
    ).order_by(Registration.id).with_for_update().all()
    if len(campers) != len(set(camper_ids)):
        raise NotFoundError('Some of those campers are not in this camp. Load the list again.')
    camp = Camp.query.filter_by(id=camp_id).one()
    paid = paid_by(set(camper_ids))
    changed, skipped = [], []
    for camper in campers:
        owes = round(float(camper.total_amount) - paid[camper.id], 2)
        problem = _why_not(camper, camp, owes) if arrived else None
        if problem:
            skipped.append({'id': camper.id, 'name': camper.full_name, 'reason': problem})
        elif camper.has_checked_in != arrived:
            _mark(camper, arrived, user)
            changed.append(camper.id)
    db.session.commit()
    return {'changed': changed, 'skipped': skipped}


def _why_not(camper: Registration, camp: Camp, owes: float) -> Optional[str]:
    if camper.status != Registration.REGISTERED:
        return 'Not registered'
    if _must_pay_first(camp, owes):
        return f'Owes GHS {owes:.2f}. Paid campers only.'
    return None


def _must_pay_first(camp: Camp, owes: float) -> bool:
    return owes > 0 and not camp.allow_unpaid_checkin


def _mark(camper: Registration, arrived: bool, user) -> None:
    camper.has_checked_in = arrived
    camper.checked_in_at = utc_now() if arrived else None
    camper.checked_in_by = user.id if arrived else None
    record_change('camper.check_in' if arrived else 'camper.check_out', camper)


def church_progress(camp_id: str) -> List[Dict[str, Any]]:
    """How far along each church with campers here is, by name."""
    campers = db.session.query(
        Registration.id, Registration.church_id, Registration.has_checked_in, Registration.total_amount
    ).filter_by(camp_id=camp_id, status=Registration.REGISTERED).all()
    paid = paid_by([camper.id for camper in campers])
    housed = {camper_id for camper_id, in db.session.query(RoomAllocation.registration_id).filter_by(
        camp_id=camp_id, is_active=True)}
    registered = Counter(camper.church_id for camper in campers)
    arrived = Counter(camper.church_id for camper in campers if camper.has_checked_in)
    no_room = Counter(camper.church_id for camper in campers if camper.id not in housed)
    owing = Counter(
        camper.church_id for camper in campers if round(float(camper.total_amount) - paid[camper.id], 2) > 0
    )
    churches = Church.query.filter(Church.id.in_(list(registered))).order_by(Church.name)
    return [{
        'id': church.id, 'name': church.name, 'registered': registered[church.id], 'arrived': arrived[church.id],
        'without_room': no_room[church.id], 'owing': owing[church.id],
    } for church in churches]
