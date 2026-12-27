"""
Who may call each API route.

Every route has exactly one rule in ``ACCESS_RULES``. The check runs before the view and
before input is parsed, and a route without a rule is refused, so forgetting to protect a
new route fails closed. ``tests/test_access.py`` also fails when a rule is missing.
"""

from dataclasses import dataclass
from typing import Optional, Tuple, Type

from flask import current_app, g, request
from flask_jwt_extended import get_jwt, get_jwt_identity, verify_jwt_in_request

from app.camp import models as camp_models
from app.user.models import User

from .api_errors import AuthenticationError, AuthorizationError, NotFoundError

CAMPER_TOKEN = 'camper'
MANAGER_ROLE = 'camp_manager'

# Route parameters that name a record, and the model each one belongs to.
RECORD_MODELS = {
    'registration_id': camp_models.Registration,
    'link_id': camp_models.RegistrationLink,
    'field_id': camp_models.CustomField,
    'church_id': camp_models.Church,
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


def allow(*permissions: str, allocation_model: Optional[Type] = None) -> Rule:
    """Camp staff holding any one of these page permissions."""
    return Rule('camp', permissions, allocation_model=allocation_model)


def _room_allocation(*permissions: str) -> Rule:
    return allow(*permissions, allocation_model=camp_models.RoomAllocation)


def _food_allocation(*permissions: str) -> Rule:
    return allow(*permissions, allocation_model=camp_models.FoodAllocation)


# Pages that must look campers up to do their job.
CAMPER_READERS = (
    'registrations', 'payments', 'pledges', 'purchases', 'room_allocations', 'food_allocations',
)

ACCESS_RULES = {
    'api_info': PUBLIC,
    'health_check': PUBLIC,

    # Accounts
    'user.login': PUBLIC,
    'user.refresh': PUBLIC,  # checks its own refresh token
    'user.register': ANY_MANAGER,
    'user.logout': SIGNED_IN,
    'user.get_current_user': SIGNED_IN,
    'user.update_current_user': SIGNED_IN,
    'user.change_password': SIGNED_IN,

    # Public sign-up, then the camper's own record
    'public.get_registration_form_by_token': PUBLIC,
    'public.submit_registration_by_token': PUBLIC,
    'public.check_registration_link': PUBLIC,
    'camp.get_registration_form': PUBLIC,
    'camp.submit_registration': PUBLIC,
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
    'camp.get_camp_stats': MEMBER,
    'camp.get_churches': MEMBER,
    'camp.create_church': MANAGER,
    'camp.create_churches': MANAGER,
    'camp.update_church': MANAGER,
    'camp.delete_church': MANAGER,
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
    'camp.get_registrations': allow(*CAMPER_READERS),
    'camp.get_registration': allow(*CAMPER_READERS),
    'camp.update_registration': allow('registrations'),
    'camp.cancel_registration': allow('registrations'),
    'camp.update_checkin_status': allow('registrations'),
    'camp.update_payment_status': allow('payments'),
    'camp.generate_camper_qr_code': allow('registrations'),
    # These two name the camper in the body, so the view calls require_camp_access itself.
    'camp.decode_qr_code': SIGNED_IN,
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
    'camp.get_available_rooms': allow('rooms', 'room_allocations'),
    'camp.get_room': allow('rooms', 'room_allocations'),
    'camp.create_room': allow('rooms'),
    'camp.update_room': allow('rooms'),
    'camp.delete_room': allow('rooms'),
    'camp.get_camp_room_allocations': allow('rooms', 'room_allocations'),
    'camp.allocate_room': allow('room_allocations'),
    'camp.get_room_allocation': _room_allocation('rooms', 'room_allocations'),
    'camp.update_room_allocation': _room_allocation('room_allocations'),
    'camp.deallocate_room': _room_allocation('room_allocations'),

    # Meals
    'camp.get_camp_foods': allow('food', 'food_allocations'),
    'camp.get_food': allow('food', 'food_allocations'),
    'camp.get_food_stats': allow('food', 'food_allocations'),
    'camp.create_food': allow('food'),
    'camp.update_food': allow('food'),
    'camp.delete_food': allow('food'),
    'camp.get_camp_food_allocations': allow('food', 'food_allocations'),
    'camp.get_daily_food_summary': allow('food', 'food_allocations'),
    'camp.get_camper_food_allocations': allow('food', 'food_allocations'),
    'camp.allocate_food': allow('food_allocations'),
    'camp.bulk_allocate_food': allow('food_allocations'),
    'camp.get_food_allocation': _food_allocation('food', 'food_allocations'),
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


def camp_grant(user: User, camp_id: str) -> Optional[Grant]:
    """This person's access to this camp, or None when they do not belong to it."""
    membership = camp_models.CampWorker.query.filter_by(
        user_id=user.id, camp_id=camp_id
    ).first()
    if membership is None:
        return None
    return Grant(
        is_manager=user.role == MANAGER_ROLE,
        permissions=frozenset(user.permissions or []),
    )


def require_camp_access(camp_id: str, rule: Rule, hidden: bool = True) -> Grant:
    """
    Check the signed-in person against one camp, or raise.

    ``hidden`` answers "not found" to people outside the camp, so a guessed record ID
    does not reveal that the record exists.
    """
    grant = camp_grant(g.current_user, camp_id)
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
        return
    _require_route_camp(rule)


def _sign_in() -> None:
    """Load the staff member named by the token."""
    verify_jwt_in_request()
    user = None
    if get_jwt().get('kind') != CAMPER_TOKEN:
        user = User.query.filter_by(id=get_jwt_identity()).first()
    if user is None:
        raise AuthenticationError('Sign in again to continue')
    g.current_user = user
    g.current_user_id = str(user.id)


def _require_own_record() -> None:
    """A camper's token opens the one registration it was issued for."""
    verify_jwt_in_request()
    if get_jwt().get('kind') != CAMPER_TOKEN:
        raise AuthenticationError('Enter your camper code to continue')
    if get_jwt_identity() != request.view_args['registration_id']:
        raise NotFoundError()


def _require_manager_account(rule: Rule) -> None:
    if rule.managers_only and g.current_user.role != MANAGER_ROLE:
        raise AuthorizationError('Only a camp manager can do this')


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
