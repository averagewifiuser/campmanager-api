"""
Who may call each API route.

Every route has exactly one rule in ``ACCESS_RULES``. The check runs before the view and
before input is parsed, and a route without a rule is refused, so forgetting to protect a
new route fails closed. ``tests/test_access.py`` also fails when a rule is missing.
"""

from dataclasses import dataclass
from datetime import timezone
from typing import Optional, Tuple, Type

from flask import current_app, g, request
from flask_jwt_extended import get_jwt, get_jwt_identity, verify_jwt_in_request

from app.camp import models as camp_models
from app.organisation.access import has_ended, managed_organisations, membership_of
from app.organisation.jobs import PAGE_PERMISSIONS, pages_for
from app.organisation.models import Organisation
from app.user.models import User

from .api_errors import AuthenticationError, AuthorizationError, NotFoundError

CAMPER_TOKEN = 'camper'

# Route parameters that name a record, and the model each one belongs to.
RECORD_MODELS = {
    'registration_id': camp_models.Registration,
    'link_id': camp_models.RegistrationLink,
    'field_id': camp_models.CustomField,
    'category_id': camp_models.Category,
    'financial_id': camp_models.Financial,
    'payment_id': camp_models.Payment,
    'inventory_id': camp_models.Inventory,
    'purchase_id': camp_models.Purchase,
    'pledge_id': camp_models.Pledge,
    'fulfillment_id': camp_models.PledgeFulfillment,
    'room_id': camp_models.Room,
    'food_id': camp_models.Food,
}


@dataclass(frozen=True)
class Rule:
    """One route's access rule. ``permissions`` is any-of; empty means any member."""
    kind: str
    permissions: Tuple[str, ...] = ()
    managers_only: bool = False
    allocation_model: Optional[Type] = None


PUBLIC = Rule('public')
SIGNED_IN = Rule('signed_in')
ANY_MANAGER = Rule('signed_in', managers_only=True)
OWN_RECORD = Rule('camper')
MEMBER = Rule('camp')
MANAGER = Rule('camp', managers_only=True)
ORGANISATION_MANAGER = Rule('organisation', managers_only=True)
ORGANISATION_MEMBER = Rule('organisation')


def allow(*permissions: str, allocation_model: Optional[Type] = None) -> Rule:
    """Camp staff holding any one of these page permissions."""
    return Rule('camp', permissions, allocation_model=allocation_model)


def _room_allocation(*permissions: str) -> Rule:
    return allow(*permissions, allocation_model=camp_models.RoomAllocation)


def _food_allocation(*permissions: str) -> Rule:
    return allow(*permissions, allocation_model=camp_models.FoodAllocation)


# Pages that must look campers up to do their job.
CAMPER_READERS = (
    'registrations', 'check_in', 'payments', 'pledges', 'purchases', 'room_allocations', 'food_allocations',
)

ACCESS_RULES = {
    'api_info': PUBLIC,
    'health_check': PUBLIC,

    # Accounts
    'user.login': PUBLIC,
    'user.refresh': PUBLIC,  # checks its own refresh token
    'user.request_code': PUBLIC,
    'user.verify_code': PUBLIC,
    'user.logout': SIGNED_IN,
    'user.get_current_user': SIGNED_IN,
    'user.update_current_user': SIGNED_IN,
    'user.change_password': SIGNED_IN,

    # Organisations
    'organisation.get_logo': PUBLIC,
    'organisation.get_organisation': ORGANISATION_MEMBER,
    'organisation.edit_organisation': ORGANISATION_MANAGER,
    'organisation.set_logo': ORGANISATION_MANAGER,
    'organisation.remove_logo': ORGANISATION_MANAGER,
    'organisation.get_history': ORGANISATION_MANAGER,
    'organisation.list_team': ORGANISATION_MANAGER,
    'organisation.add_person': ORGANISATION_MANAGER,
    'organisation.set_manager': ORGANISATION_MANAGER,
    'organisation.remove_person': ORGANISATION_MANAGER,
    'organisation.reset_sign_in': ORGANISATION_MANAGER,
    'organisation.set_job': ORGANISATION_MANAGER,
    'organisation.end_job': ORGANISATION_MANAGER,
    'organisation.list_churches': ORGANISATION_MANAGER,
    'organisation.add_church': ORGANISATION_MANAGER,
    'organisation.import_churches': ORGANISATION_MANAGER,
    'organisation.edit_church': ORGANISATION_MANAGER,
    'organisation.delete_church': ORGANISATION_MANAGER,

    # Public sign-up, then the camper's own record
    'public.get_form': PUBLIC,
    'public.submit': PUBLIC,
    'public.join_waitlist': PUBLIC,
    'public.get_program': PUBLIC,
    'camper.request_otp': PUBLIC,
    'camper.verify_otp': PUBLIC,
    'camper.get_registration': OWN_RECORD,
    'camper.update_registration': OWN_RECORD,
    'camper.get_form': OWN_RECORD,
    'camper.get_qr_code': OWN_RECORD,

    # Camp and its set-up
    'camp.get_camps': SIGNED_IN,
    'camp.create_camp': ANY_MANAGER,
    'camp.get_camp': MEMBER,
    'camp.update_camp': MANAGER,
    'camp.delete_camp': MANAGER,
    'day.get_overview': MEMBER,
    'day.list_sessions': MEMBER,
    'day.add_session': MANAGER,
    'day.edit_session': MANAGER,
    'day.delete_session': MANAGER,
    'camp.get_churches': MEMBER,
    'camp.get_categories': MEMBER,
    'camp.create_category': MANAGER,
    'camp.update_category': MANAGER,
    'camp.delete_category': MANAGER,
    'camp.get_custom_fields': MEMBER,
    'camp.create_custom_field': MANAGER,
    'camp.update_custom_field': MANAGER,
    'camp.delete_custom_field': MANAGER,
    'camp.get_registration_links': allow('registrations'),
    'camp.get_registration_link': allow('registrations'),
    'camp.create_registration_link': MANAGER,
    'camp.update_registration_link': MANAGER,
    'camp.toggle_registration_link': MANAGER,
    'camp.delete_registration_link': MANAGER,

    # Campers
    'people.list_campers': allow(*CAMPER_READERS),
    'people.find_at_desk': allow(*CAMPER_READERS),
    'people.get_camper': allow(*CAMPER_READERS),
    'people.add_camper': allow('registrations'),
    'people.edit_camper': allow('registrations'),
    'people.approve': allow('registrations'),
    'people.cancel': allow('registrations'),
    'people.restore': allow('registrations'),
    'people.check_in': allow('registrations', 'check_in'),
    'people.check_in_many': allow('registrations', 'check_in'),
    'people.church_progress': allow('registrations', 'check_in'),
    'people.list_groups': allow('registrations', 'payments'),
    'people.list_waitlist': allow('registrations'),
    'people.offer_place': allow('registrations'),
    'people.remove_from_waitlist': allow('registrations'),
    # Names the camper in the body, so the view calls require_camp_access itself.
    'camp.email_qr_code': SIGNED_IN,

    # Money
    'money.list_payments': allow('payments'),
    'money.record_payment': allow('payments'),
    'money.void_payment': allow('payments'),
    'money.list_entries': allow('financials'),
    'money.list_counted_twice': allow('financials'),
    'money.add_entry': allow('financials'),
    'money.get_entry': allow('financials'),
    'money.edit_entry': allow('financials'),
    'money.delete_entry': allow('financials'),
    'money.restore_entry': allow('financials'),
    'money.get_history': MANAGER,
    'report.get_camp_report': allow('financials'),

    # Pledges
    'camp.get_camp_pledges': allow('pledges'),
    'camp.create_pledge': allow('pledges'),
    'camp.get_pledge': allow('pledges'),
    'camp.update_pledge': allow('pledges'),
    'camp.delete_pledge': allow('pledges'),
    'camp.change_pledge_status': allow('pledges'),
    'camp.get_pledge_stats': allow('pledges'),
    'camp.get_camper_pledges': allow('pledges'),
    'camp.get_pledge_fulfillments': allow('pledges'),
    'camp.add_pledge_fulfillment': allow('pledges'),
    'camp.delete_pledge_fulfillment': allow('pledges'),

    # Shop
    'camp.get_camp_inventory': allow('inventory', 'purchases'),
    'camp.get_inventory_item': allow('inventory', 'purchases'),
    'camp.create_inventory_item': allow('inventory'),
    'camp.update_inventory_item': allow('inventory'),
    'camp.delete_inventory_item': allow('inventory'),
    'camp.get_camp_purchases': allow('purchases'),
    'camp.create_purchase': allow('purchases'),
    'camp.get_purchase': allow('purchases'),
    'camp.update_purchase': allow('purchases'),
    'camp.delete_purchase': allow('purchases'),

    # Rooms
    'camp.get_camp_rooms': allow('rooms', 'room_allocations'),
    'camp.get_room': allow('rooms', 'room_allocations'),
    'camp.create_room': allow('rooms'),
    'day.add_room_batch': allow('rooms'),
    'camp.update_room': allow('rooms'),
    'camp.delete_room': allow('rooms'),
    'camp.get_camp_room_allocations': allow('rooms', 'room_allocations'),
    'camp.allocate_room': allow('room_allocations'),
    'day.suggest_rooms': allow('room_allocations'),
    'day.fill_rooms': allow('room_allocations'),
    'camp.get_room_allocation': _room_allocation('rooms', 'room_allocations'),
    'camp.update_room_allocation': _room_allocation('room_allocations'),
    'camp.deallocate_room': _room_allocation('room_allocations'),

    # Meals
    'camp.get_camp_foods': allow('food', 'food_allocations'),
    'camp.get_food': allow('food', 'food_allocations'),
    'camp.create_food': allow('food'),
    'camp.update_food': allow('food'),
    'camp.delete_food': allow('food'),
    'day.list_meals': allow('food', 'food_allocations'),
    'day.list_served': allow('food', 'food_allocations'),
    'day.serve_meal': allow('food_allocations'),
    'camp.deallocate_food': _food_allocation('food_allocations'),
}

# Endpoints Flask and APIFlask add themselves: static files and the API documentation.
FRAMEWORK_ENDPOINTS = ('static', 'openapi')


@dataclass(frozen=True)
class Grant:
    """What one person may do in one camp."""
    is_manager: bool
    permissions: frozenset

    def allows(self, rule: Rule) -> bool:
        if self.is_manager:
            return True
        if rule.managers_only:
            return False
        return not rule.permissions or bool(self.permissions & set(rule.permissions))


def camp_grant(user: User, camp: camp_models.Camp) -> Optional[Grant]:
    """This person's access to this camp, or None when they do not belong to it."""
    membership = membership_of(user, camp.organisation_id)
    if membership and membership.is_manager:
        return Grant(is_manager=True, permissions=frozenset(PAGE_PERMISSIONS))
    worker = camp_models.CampWorker.query.filter_by(user_id=user.id, camp_id=camp.id).first()
    if worker is None:
        return None
    if has_ended(worker):
        raise AuthorizationError('Your access to this camp has ended. A manager can give you more time.')
    return Grant(is_manager=False, permissions=frozenset(pages_for(worker.job, worker.permissions)))


def require_camp_access(camp_id: str, rule: Rule, hidden: bool = True) -> Grant:
    """
    Check the signed-in person against one camp, or raise.

    ``hidden`` answers "not found" to people outside the camp, so a guessed record ID
    does not reveal that the record exists.
    """
    camp = camp_models.Camp.query.filter_by(id=camp_id).first()
    grant = camp_grant(g.current_user, camp) if camp else None
    if grant is None:
        if hidden:
            raise NotFoundError()
        raise AuthorizationError('You can only access your own camps')
    if not grant.allows(rule):
        raise AuthorizationError('Your job in this camp does not include this page')
    g.current_grant = grant
    g.camp_id = camp_id
    return grant


def enforce_access() -> None:
    """Check the current request against its rule. Runs before every request."""
    endpoint = request.endpoint
    if endpoint is None or request.method == 'OPTIONS':
        return
    if endpoint.split('.')[0] in FRAMEWORK_ENDPOINTS:
        return

    rule = ACCESS_RULES.get(endpoint)
    if rule is None:
        current_app.logger.error(f"Route {endpoint} has no access rule; refusing the request")
        raise AuthorizationError()
    if rule.kind == 'public':
        return
    if rule.kind == 'camper':
        _require_own_record()
        return
    _sign_in()
    if rule.kind == 'signed_in':
        _require_manager_account(rule)
    elif rule.kind == 'organisation':
        _require_organisation(rule)
    else:
        _require_route_camp(rule)


def signed_in_user() -> User:
    """The staff member named by the current token, unless a manager has ended their session."""
    user = None
    if get_jwt().get('kind') != CAMPER_TOKEN:
        user = User.query.filter_by(id=get_jwt_identity()).first()
    if user is None or _was_signed_out(user):
        raise AuthenticationError('Sign in again to continue')
    return user


def _was_signed_out(user: User) -> bool:
    if user.sessions_valid_from is None:
        return False
    valid_from = user.sessions_valid_from.replace(tzinfo=timezone.utc)
    return get_jwt()['iat'] < int(valid_from.timestamp())


def _sign_in() -> None:
    verify_jwt_in_request()
    g.current_user = signed_in_user()
    g.current_user_id = str(g.current_user.id)


def _require_organisation(rule: Rule) -> None:
    organisation = Organisation.query.filter_by(id=request.view_args['organisation_id']).first()
    membership = membership_of(g.current_user, organisation.id) if organisation else None
    if membership is None:
        raise NotFoundError('Organisation not found')
    if rule.managers_only and not membership.is_manager:
        raise AuthorizationError('Only a manager can do this')
    g.organisation = organisation


def _require_own_record() -> None:
    """A camper's token opens the one registration it was issued for."""
    verify_jwt_in_request()
    if get_jwt().get('kind') != CAMPER_TOKEN:
        raise AuthenticationError('Enter your camper code to continue')
    if get_jwt_identity() != request.view_args['registration_id']:
        raise NotFoundError()


def _require_manager_account(rule: Rule) -> None:
    if rule.managers_only and not managed_organisations(g.current_user):
        raise AuthorizationError('Only a manager can do this')


def _require_route_camp(rule: Rule) -> None:
    """Find the camp a route is about, from the camp itself or the record it names."""
    args = request.view_args or {}
    camp_id = args.get('camp_id')
    if camp_id:
        camp = camp_models.Camp.query.filter_by(id=camp_id).first()
        if camp is None:
            raise NotFoundError('Camp not found')
        require_camp_access(camp_id, rule, hidden=False)
        return
    record = _route_record(args, rule)
    if record is None:
        raise NotFoundError()
    require_camp_access(record.camp_id, rule)


def _route_record(args: dict, rule: Rule):
    if 'allocation_id' in args:
        return rule.allocation_model.query.filter_by(id=args['allocation_id']).first()
    for name, record_id in args.items():
        if name in RECORD_MODELS:
            return RECORD_MODELS[name].query.filter_by(id=record_id).first()
    return None
