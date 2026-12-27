"""Adding people to an organisation, giving them jobs, and taking access away."""

from datetime import date
from typing import Any, Dict, List, Optional

from flask import current_app

from app._shared.api_errors import ConflictError, NotFoundError, ValidationError
from app._shared.one_time_code import utc_now
from app._shared.phone import normalise_phone
from app.camp.audit import record_change
from app.camp.models import Camp, CampWorker
from app.extensions import db
from app.integrations.messages import send_email, send_text
from app.user.models import User

from .access import access_ends, has_ended
from .jobs import pages_for
from .models import MANAGER, VOLUNTEER, Membership, Organisation

LAST_MANAGER_MESSAGE = 'An organisation needs at least one manager. Make someone else a manager first.'


def list_team(organisation: Organisation) -> List[Dict[str, Any]]:
    """Everyone in the organisation, managers first, then by name."""
    memberships = Membership.query.options(db.joinedload(Membership.user)).filter_by(
        organisation_id=organisation.id
    ).all()
    workers = CampWorker.query.join(Camp).options(db.contains_eager(CampWorker.camp)).filter(
        Camp.organisation_id == organisation.id
    ).all()
    jobs: Dict[str, List[Dict[str, Any]]] = {}
    for worker in workers:
        jobs.setdefault(worker.user_id, []).append(_job_view(worker))
    people = [_person_view(membership, jobs.get(membership.user_id, [])) for membership in memberships]
    return sorted(people, key=lambda person: (not person['is_manager'], person['full_name'].lower()))


def add_person(organisation: Organisation, data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Add someone by phone or email and tell them how to sign in.

    Someone who already has an account keeps it, with the name they chose.
    """
    is_manager = data['job'] == MANAGER
    camp = None if is_manager else _camp_in(organisation, data.get('camp_id'))
    user = find_person(data['contact']) or _new_person(data['contact'], data['full_name'])
    membership = _membership(organisation, user)
    if membership is None:
        membership = Membership(user=user, organisation=organisation, role=VOLUNTEER)
        db.session.add(membership)
        db.session.flush()
    if is_manager:
        membership.role = MANAGER
    else:
        _give_job(user, camp, data)
    record_change('team.add', user, camp_id=camp.id if camp else None, organisation_id=organisation.id,
                  after={'name': user.full_name, 'job': data['job']})
    db.session.commit()
    _send_welcome(organisation, user, camp)
    return get_person(organisation, user.id)


def get_person(organisation: Organisation, user_id: str) -> Dict[str, Any]:
    for person in list_team(organisation):
        if person['id'] == user_id:
            return person
    raise NotFoundError('That person is not in your team')


def set_manager(organisation: Organisation, user_id: str, is_manager: bool) -> Dict[str, Any]:
    membership = _required_membership(organisation, user_id)
    if membership.is_manager and not is_manager:
        _keep_one_manager(organisation)
    before, membership.role = membership.role, MANAGER if is_manager else VOLUNTEER
    record_change('team.role', membership.user, organisation_id=organisation.id,
                  before={'role': before}, after={'role': membership.role})
    db.session.commit()
    return get_person(organisation, user_id)


def set_job(organisation: Organisation, user_id: str, camp_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """Give someone a job in one camp, or change the one they have."""
    user = _required_membership(organisation, user_id).user
    camp = _camp_in(organisation, camp_id)
    before = _give_job(user, camp, data)
    record_change('team.job', user, camp_id=camp.id, organisation_id=organisation.id,
                  before=before, after={'job': data['job'], 'access_ends': data.get('access_ends')})
    db.session.commit()
    return get_person(organisation, user_id)


def end_job(organisation: Organisation, user_id: str, camp_id: str) -> Dict[str, Any]:
    user = _required_membership(organisation, user_id).user
    camp = _camp_in(organisation, camp_id)
    CampWorker.query.filter_by(user_id=user.id, camp_id=camp.id).delete()
    record_change('team.job_ended', user, camp_id=camp.id, organisation_id=organisation.id)
    db.session.commit()
    return get_person(organisation, user_id)


def remove_person(organisation: Organisation, user_id: str) -> None:
    """End all of someone's access here. Their account and past entries stay."""
    membership = _required_membership(organisation, user_id)
    if membership.is_manager:
        _keep_one_manager(organisation)
    camp_ids = [camp.id for camp in organisation.camps]
    CampWorker.query.filter(
        CampWorker.user_id == user_id, CampWorker.camp_id.in_(camp_ids)
    ).delete(synchronize_session=False)
    record_change('team.remove', membership.user, organisation_id=organisation.id,
                  before={'name': membership.user.full_name, 'role': membership.role})
    db.session.delete(membership)
    db.session.commit()


def reset_sign_in(organisation: Organisation, user_id: str, contact: str) -> Dict[str, Any]:
    """
    Someone lost their phone: sign them out everywhere and send codes to a new number or email.

    Only for people in no other organisation, so one manager cannot take over an account that
    opens someone else's camps.
    """
    user = _required_membership(organisation, user_id).user
    if len(user.memberships) > 1:
        raise ConflictError('This person is in another organisation too, so they must change this themselves')
    owner = find_person(contact)
    if owner and owner.id != user.id:
        raise ConflictError('Someone else already signs in with that phone or email')
    _set_contact(user, contact)
    user.password_hash = None
    user.otp_hash = None
    user.sessions_valid_from = utc_now()
    record_change('team.reset_sign_in', user, organisation_id=organisation.id)
    db.session.commit()
    return get_person(organisation, user_id)


def find_person(contact: str) -> Optional[User]:
    """The account that signs in with this phone or email."""
    if '@' in contact:
        return User.query.filter_by(email=contact.strip().lower()).first()
    phone = normalise_phone(contact)
    return User.query.filter_by(phone=phone).first() if phone else None


def _new_person(contact: str, full_name: str) -> User:
    user = User(full_name=full_name.strip(), role='volunteer', permissions=[])
    _set_contact(user, contact)
    db.session.add(user)
    db.session.flush()
    return user


def _set_contact(user: User, contact: str) -> None:
    if '@' in contact:
        user.email = contact.strip().lower()
        return
    phone = normalise_phone(contact)
    if phone is None:
        raise ValidationError('Enter a full phone number or an email address')
    user.phone = phone


def _give_job(user: User, camp: Camp, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Set someone's job in a camp. Returns what they had before."""
    worker = CampWorker.query.filter_by(user_id=user.id, camp_id=camp.id).first()
    before = None
    if worker is None:
        worker = CampWorker(user_id=user.id, camp_id=camp.id, role='volunteer')
        db.session.add(worker)
    else:
        before = {'job': worker.job or 'custom', 'access_ends': worker.access_ends}
    is_custom = data['job'] == 'custom'
    worker.job = None if is_custom else data['job']
    worker.permissions = data.get('permissions') or [] if is_custom else []
    worker.access_ends = data.get('access_ends')
    return before


def _send_welcome(organisation: Organisation, user: User, camp: Optional[Camp]) -> None:
    where = camp.name if camp else organisation.name
    link = f"{current_app.config['FRONTEND_URL']}/login"
    contact = user.phone or user.email
    text = (
        f'Hi {user.full_name}, you have been added to the team for {where}. '
        f'Sign in at {link} with {contact}. We will send you a code.'
    )
    if user.phone:
        send_text(organisation, user.phone, text)
    else:
        send_email(user.email, f'You are on the team for {where}', text)


def _camp_in(organisation: Organisation, camp_id: Optional[str]) -> Camp:
    camp = Camp.query.filter_by(id=camp_id, organisation_id=organisation.id).first()
    if camp is None:
        raise ValidationError('Choose one of your camps')
    return camp


def _membership(organisation: Organisation, user: User) -> Optional[Membership]:
    return Membership.query.filter_by(user_id=user.id, organisation_id=organisation.id).first()


def _required_membership(organisation: Organisation, user_id: str) -> Membership:
    membership = Membership.query.filter_by(user_id=user_id, organisation_id=organisation.id).first()
    if membership is None:
        raise NotFoundError('That person is not in your team')
    return membership


def _keep_one_manager(organisation: Organisation) -> None:
    managers = Membership.query.filter_by(
        organisation_id=organisation.id, role=MANAGER
    ).with_for_update().all()
    if len(managers) == 1:
        raise ConflictError(LAST_MANAGER_MESSAGE)


def _job_view(worker: CampWorker) -> Dict[str, Any]:
    return {
        'camp_id': worker.camp_id,
        'camp_name': worker.camp.name,
        'job': worker.job or 'custom',
        'permissions': pages_for(worker.job, worker.permissions),
        'access_ends': access_ends(worker).isoformat(),
        'has_ended': has_ended(worker),
    }


def _person_view(membership: Membership, jobs: List[Dict[str, Any]]) -> Dict[str, Any]:
    user = membership.user
    return {
        'id': user.id,
        'full_name': user.full_name,
        'phone': user.phone,
        'email': user.email,
        'is_manager': membership.is_manager,
        'jobs': [] if membership.is_manager else sorted(jobs, key=lambda job: job['access_ends'], reverse=True),
        'is_invited': user.last_sign_in_at is None and not user.password_hash,
        'last_sign_in_at': user.last_sign_in_at.isoformat() if user.last_sign_in_at else None,
    }
