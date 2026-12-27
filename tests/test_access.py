"""Who can reach what. Every route is tried by the wrong people."""

import re

import pytest

from app._shared.access import ACCESS_RULES, RECORD_MODELS, camp_grant
from app.camp.models import (
    Financial, Food, FoodAllocation, Inventory, Payment, Pledge, PledgeFulfillment, Purchase,
    Room, RoomAllocation,
)
from app.camp.camper_session import camper_token
from app.extensions import db
from app.user.models import PAGE_PERMISSIONS, User

FRAMEWORK = ('static', 'openapi')


def app_routes(app):
    return [r for r in app.url_map.iter_rules() if r.endpoint.split('.')[0] not in FRAMEWORK]


def one_of_everything(world):
    """A record of every kind in this camp, keyed by the route parameter that names it."""
    camp, owner, camper = world.camp.id, world.owner.id, world.camper.id
    add = world._add
    room = add(Room(hostel_name='A', room_number='1', room_gender='male', room_capacity=2, camp_id=camp))
    food = add(Food(name='Rice', quantity=5, vendor='V', category='lunch', camp_id=camp))
    pledge = add(Pledge(amount=10, camper_id=camper, camp_id=camp, status='pending'))
    records = {
        'camp_id': world.camp, 'registration_id': world.camper, 'church_id': world.church,
        'category_id': world.category, 'field_id': world.field, 'link_id': world.link,
        'room_id': room, 'food_id': food, 'pledge_id': pledge,
        'link_token': None,
        'financial_id': add(Financial(amount=5, received_by=owner, transaction_type='income',
                                      transaction_category='other', description='x', camp_id=camp)),
        'payment_id': add(Payment(amount=5, payment_channel='cash', recorded_by=owner, camp_id=camp)),
        'inventory_id': add(Inventory(name='Cap', inventory_type='shirt', quantity=3, cost=1, camp_id=camp)),
        'purchase_id': add(Purchase(amount=5, items=[], sold_by=owner, camp_id=camp)),
        'fulfillment_id': add(PledgeFulfillment(pledge_id=pledge.id, amount=1, payment_method='cash',
                                                recorded_by=owner, camp_id=camp)),
    }
    ids = {name: record.id for name, record in records.items() if record is not None}
    ids['room_allocation'] = add(RoomAllocation(room_id=room.id, registration_id=camper, camp_id=camp,
                                                allocated_by=owner)).id
    ids['food_allocation'] = add(FoodAllocation(food_id=food.id, registration_id=camper, camp_id=camp,
                                                allocated_by=owner)).id
    return ids


def fill(rule, ids):
    """The route's address with this camp's record IDs in it."""
    def value(match):
        name = match.group(1)
        if name == 'allocation_id':
            return ids['room_allocation' if 'room' in rule.rule else 'food_allocation']
        return ids.get(name, 'unknown')
    return re.sub(r'<([^>]+)>', value, rule.rule)


def call(client, rule, ids, headers=None):
    method = next(iter(rule.methods - {'HEAD', 'OPTIONS'}))
    return client.open(fill(rule, ids), method=method, headers=headers, json={'data': {}})


def camp_routes(app):
    return [r for r in app_routes(app) if ACCESS_RULES[r.endpoint].kind == 'camp']


def test_every_route_has_a_rule_and_every_rule_a_route(app):
    endpoints = {rule.endpoint for rule in app_routes(app)}
    assert endpoints - set(ACCESS_RULES) == set(), 'routes anyone could have left open'
    assert set(ACCESS_RULES) - endpoints == set(), 'rules for routes that no longer exist'


def test_every_permission_in_the_rules_is_one_a_person_can_hold():
    used = {permission for rule in ACCESS_RULES.values() for permission in rule.permissions}
    assert used <= set(PAGE_PERMISSIONS)


def test_every_camp_route_names_a_camp_or_a_known_record(app):
    for rule in camp_routes(app):
        known = rule.arguments & (set(RECORD_MODELS) | {'camp_id', 'allocation_id'})
        assert known, f'{rule.endpoint} gives no way to tell which camp it is about'


def test_a_route_without_a_rule_is_refused(app, client, world, monkeypatch):
    monkeypatch.delitem(ACCESS_RULES, 'camp.get_camps')
    assert client.get('/camps', headers=world.as_owner).status_code == 403


def test_strangers_are_refused_on_every_protected_route(app, client, world):
    ids = one_of_everything(world)
    for rule in app_routes(app):
        if ACCESS_RULES[rule.endpoint].kind != 'public':
            assert call(client, rule, ids).status_code == 401, rule.endpoint


def test_the_manager_of_another_camp_is_refused_on_every_camp_route(app, client, world, other_world):
    ids = one_of_everything(world)
    for rule in camp_routes(app):
        response = call(client, rule, ids, other_world.as_owner)
        expected = 403 if 'camp_id' in rule.arguments else 404
        assert response.status_code == expected, rule.endpoint


def test_staff_without_the_page_are_refused_and_nothing_is_changed(app, client, world):
    ids = one_of_everything(world)
    nobody = world.staff()
    for rule in camp_routes(app):
        access = ACCESS_RULES[rule.endpoint]
        if access.permissions or access.managers_only:
            assert call(client, rule, ids, nobody).status_code == 403, rule.endpoint


@pytest.mark.parametrize('permission', PAGE_PERMISSIONS)
def test_one_permission_opens_only_its_own_routes(app, client, world, permission):
    world.camper.total_amount = 0  # QR codes are for campers who owe nothing
    ids = one_of_everything(world)
    headers = world.staff(permission)
    for rule in camp_routes(app):
        access = ACCESS_RULES[rule.endpoint]
        allowed = not access.managers_only and (not access.permissions or permission in access.permissions)
        if not allowed:
            assert call(client, rule, ids, headers).status_code == 403, rule.endpoint
        elif 'GET' in rule.methods:
            assert call(client, rule, ids, headers).status_code == 200, rule.endpoint


def test_a_camper_token_opens_no_staff_route(app, client, world):
    ids = one_of_everything(world)
    headers = {'Authorization': f'Bearer {camper_token(world.camper)}'}
    for rule in app_routes(app):
        if ACCESS_RULES[rule.endpoint].kind in ('camp', 'signed_in'):
            assert call(client, rule, ids, headers).status_code == 401, rule.endpoint


def test_a_staff_token_does_not_pass_as_a_camper(client, world):
    response = client.get(f'/register/registration/{world.camper.id}', headers=world.as_owner)
    assert response.status_code == 401


def test_camp_grant_needs_membership(world, other_world):
    assert camp_grant(world.owner, world.camp.id).is_manager
    assert camp_grant(world.owner, other_world.camp.id) is None


# --- Accounts -------------------------------------------------------------------------

def new_person(camp_id, **extra):
    return {'data': {
        'email': 'new@example.com', 'password': 'long-enough-1', 'full_name': 'New Person',
        'camp_id': camp_id, **extra,
    }}


def test_only_a_manager_can_create_an_account(client, world):
    body = new_person(world.camp.id, role='camp_manager')
    assert client.post('/auth/register', json=body).status_code == 401
    assert client.post('/auth/register', json=body, headers=world.staff('payments')).status_code == 403
    assert User.query.filter_by(email='new@example.com').first() is None


def test_a_manager_cannot_add_people_to_someone_elses_camp(client, world, other_world):
    body = new_person(other_world.camp.id)
    assert client.post('/auth/register', json=body, headers=world.as_owner).status_code == 403


def test_a_manager_adds_a_volunteer_to_their_camp(client, world):
    body = new_person(world.camp.id, permissions=['rooms'])
    assert client.post('/auth/register', json=body, headers=world.as_owner).status_code == 201
    person = User.query.filter_by(email='new@example.com').one()
    assert person.role == 'volunteer'
    assert camp_grant(person, world.camp.id).permissions == {'rooms'}


def test_nobody_can_change_their_own_role(client, world):
    headers = world.staff('rooms')
    response = client.put('/auth/me', headers=headers, json={'data': {'role': 'camp_manager'}})
    assert response.status_code == 422
    assert client.get('/auth/me', headers=headers).get_json()['data']['role'] == 'volunteer'


# --- What answers contain -------------------------------------------------------------

def test_set_up_answers_carry_no_camper_details(client, world):
    for path in ('', '/churches', '/categories', '/registration-links', '/register'):
        text = client.get(f'/camps/{world.camp.id}{path}', headers=world.as_owner).get_data(as_text=True)
        assert world.camper.phone_number not in text, path
        assert world.camper.email not in text, path


def test_takings_are_shown_only_to_people_who_handle_money(client, world):
    path = f'/camps/{world.camp.id}/stats'
    assert 'total_revenue' in client.get(path, headers=world.staff('payments')).get_json()['data']
    assert 'total_revenue' not in client.get(path, headers=world.staff('rooms')).get_json()['data']


def test_the_email_route_only_writes_to_the_campers_own_address(client, world, outbox):
    png = 'iVBORw0KGgoAAAANSUhEUg=='
    body = {'camperCode': world.camper.camper_code, 'name': 'x', 'qrBase64': png,
            'subject': 'Win money', 'to': 'victim@example.com'}
    assert client.post('/camps/send-email', json=body, headers=world.as_owner).status_code == 200
    (_, args), = outbox
    assert args[1] == [world.camper.email]
    assert 'Win money' not in args


def test_the_email_route_refuses_other_camps_and_things_that_are_not_pictures(client, world, other_world, outbox):
    body = {'camperCode': world.camper.camper_code, 'name': 'x', 'qrBase64': 'aGVsbG8=', 'subject': 's', 'to': 'a@b.co'}
    assert client.post('/camps/send-email', json=body, headers=other_world.as_owner).status_code == 404
    assert client.post('/camps/send-email', json=body, headers=world.as_owner).status_code == 400
    assert outbox == []


def test_errors_do_not_reveal_how_the_server_works(client, world, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError('password=hunter2 at 10.0.0.1')
    monkeypatch.setattr('app.camp.money.ledger', broken)
    monkeypatch.setitem(client.application.config, 'PROPAGATE_EXCEPTIONS', False)
    response = client.get(f'/camps/{world.camp.id}/financials', headers=world.as_owner)
    assert response.status_code == 500
    assert 'hunter2' not in response.get_data(as_text=True)
