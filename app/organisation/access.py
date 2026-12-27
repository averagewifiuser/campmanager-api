"""What one signed-in person may open, worked out from memberships and camp jobs."""

from datetime import date
from typing import Any, Dict, List, Optional

from app.camp.models import Camp, CampWorker
from app.extensions import db

from .jobs import PAGE_PERMISSIONS, pages_for
from .models import MANAGER, Membership


def membership_of(user, organisation_id: str) -> Optional[Membership]:
    return Membership.query.filter_by(user_id=user.id, organisation_id=organisation_id).first()


def managed_organisations(user) -> List[Any]:
    """The organisations this person manages."""
    return [membership.organisation for membership in user.memberships if membership.is_manager]


def access_ends(worker: CampWorker) -> date:
    """The last day a volunteer can open the camp: the day it ends unless a manager chose another."""
    return worker.access_ends or worker.camp.end_date


def has_ended(worker: CampWorker) -> bool:
    return access_ends(worker) < date.today()


def open_camps(user) -> List[Dict[str, Any]]:
    """Every camp this person can open now, with the pages they get in each."""
    managed = [organisation.id for organisation in managed_organisations(user)]
    opened = {
        camp.id: _camp_access(camp, True, None, PAGE_PERMISSIONS)
        for camp in Camp.query.filter(Camp.organisation_id.in_(managed)).all()
    }
    workers = CampWorker.query.options(db.joinedload(CampWorker.camp)).filter_by(user_id=user.id)
    for worker in workers:
        if worker.camp_id not in opened and not has_ended(worker):
            pages = pages_for(worker.job, worker.permissions)
            opened[worker.camp_id] = _camp_access(worker.camp, False, worker.job, pages)
    return sorted(opened.values(), key=lambda camp: camp['start_date'], reverse=True)


def _camp_access(camp: Camp, is_manager: bool, job: Optional[str], pages) -> Dict[str, Any]:
    return {
        'id': camp.id,
        'name': camp.name,
        'organisation_id': camp.organisation_id,
        'start_date': camp.start_date.isoformat(),
        'end_date': camp.end_date.isoformat(),
        'is_active': camp.is_active,
        'is_manager': is_manager,
        'job': job,
        'permissions': list(pages),
    }


def account_view(user) -> Dict[str, Any]:
    """The signed-in person, with everything the menus need."""
    return {
        'id': user.id,
        'email': user.email,
        'phone': user.phone,
        'full_name': user.full_name,
        'has_password': bool(user.password_hash),
        'organisations': [
            {**membership.organisation.brand(), 'is_manager': membership.role == MANAGER}
            for membership in user.memberships
        ],
        'camps': open_camps(user),
    }
