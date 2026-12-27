"""Campers, rooms, meals and shop: each test pins a bug that used to happen."""

import pytest

from app.camp.camper_lookup import camper_from_text
from app.camp.models import Camp, Inventory, Registration, Room, RoomAllocation
from app.extensions import db


# --- Campers --------------------------------------------------------------------------

def test_staff_can_correct_a_campers_sex_but_not_slip_in_a_payment(client, world):
    path = f'/camps/registrations/{world.camper.id}'
    response = client.put(path, headers=world.as_owner, json={'data': {'sex': 'female', 'has_paid': True}})
    assert response.status_code == 200
    db.session.refresh(world.camper)
    assert (world.camper.sex, world.camper.has_paid) == ('female', False)


def test_the_list_of_camps_counts_registered_campers_only(client, world):
    def registered():
        camps = client.get('/camps', headers=world.as_owner).get_json()['data']
        return {camp['id']: camp['registered'] for camp in camps}

    empty = world._add(Camp(name='Next camp', start_date=world.camp.start_date, end_date=world.camp.end_date,
                            location='Accra', base_fee=100, capacity=10,
                            registration_deadline=world.camp.registration_deadline,
                            organisation_id=world.camp.organisation_id))
    before = registered()[world.camp.id]
    assert (before > 0, registered()[empty.id]) == (True, 0)
    world.camper.status = Registration.CANCELLED
    db.session.commit()
    assert registered()[world.camp.id] == before - 1


# --- Finding a camper -----------------------------------------------------------------

def test_a_camper_is_found_from_every_kind_of_code(world, other_world):
    camper, mine = world.camper, [world.camp.id]
    card = '{"camperId": "%s", "camperCode": "x", "type": "camper_identification"}' % camper.id
    for text in (card, card.replace('camperId', 'camper_id'), f'https://camp.example/{camper.id}/qr-code',
                 f'https://camp.example/{camper.id}/qrcode', f' {camper.camper_code.lower()} ', camper.id):
        assert camper_from_text(text, mine).id == camper.id, text
        assert camper_from_text(text, [other_world.camp.id]) is None, text
    for text in ('', None, '{broken', '{}', 'nobody'):
        assert camper_from_text(text, mine) is None


# --- Rooms ----------------------------------------------------------------------------

@pytest.fixture
def room(world):
    return world._add(Room(hostel_name='A', room_number='1', room_gender='male', room_capacity=1,
                           extra_beds=0, camp_id=world.camp.id))


def assign(client, world, room, *people):
    body = {'data': {'room_id': room.id, 'registration_ids': [person.id for person in people]}}
    return client.post(f'/camps/{world.camp.id}/room-allocations', headers=world.as_owner, json=body)


def test_giving_someone_a_room_does_not_mean_they_arrived(client, world, room):
    assert assign(client, world, room, world.camper).status_code == 201
    db.session.refresh(world.camper)
    assert world.camper.has_checked_in is False


def test_taking_someone_out_of_a_room_does_not_undo_their_arrival(client, world, room):
    assign(client, world, room, world.camper)
    client.patch(f'/camps/registrations/{world.camper.id}/checkin', headers=world.as_owner,
                 json={'data': {'has_checked_in': True}})
    allocation = RoomAllocation.query.one()
    assert client.delete(f'/camps/room-allocations/{allocation.id}', headers=world.as_owner).status_code == 200
    db.session.refresh(world.camper)
    assert world.camper.has_checked_in is True


def test_a_bed_that_was_given_up_can_be_given_out_again(client, world, room):
    assign(client, world, room, world.camper)
    allocation = RoomAllocation.query.one()
    path = f'/camps/room-allocations/{allocation.id}'
    assert client.put(path, headers=world.as_owner, json={'data': {'is_active': False}}).status_code == 200
    assert assign(client, world, room, world.add_camper()).status_code == 201
    assert client.put(path, headers=world.as_owner, json={'data': {'is_active': True}}).status_code == 400


def test_full_damaged_and_wrong_rooms_are_refused(client, world, room):
    assert assign(client, world, room, world.camper, world.add_camper()).status_code == 400
    assert assign(client, world, room, world.add_camper(sex='female')).status_code == 400
    room.is_damaged = True
    db.session.commit()
    assert room.get_available_capacity() == 0
    assert assign(client, world, room, world.camper).status_code == 400


# --- Shop -----------------------------------------------------------------------------

def test_a_sale_of_many_items_can_be_changed_without_losing_the_seller(client, world):
    items = [world._add(Inventory(name=f'Item {n}', inventory_type='x', quantity=5, cost=1, camp_id=world.camp.id))
             for n in range(4)]
    body = {'amount': 9, 'items': [{'inventory_id': item.id, 'quantity': 1} for item in items]}
    made = client.post(f'/camps/{world.camp.id}/purchases', headers=world.as_owner, json={'data': body})
    assert made.status_code == 201, made.get_json()
    sale = made.get_json()['data']
    changed = client.put(f"/camps/purchases/{sale['id']}", headers=world.as_owner,
                         json={'data': {**body, 'amount': 8, 'camp_id': world.camp.id}})
    assert changed.status_code == 200, changed.get_json()
    assert changed.get_json()['data']['sold_by'] == world.owner.full_name


def test_an_item_can_be_deleted_by_its_id_alone(client, world):
    item = world._add(Inventory(name='Cap', inventory_type='x', quantity=5, cost=1, camp_id=world.camp.id))
    assert client.delete(f'/camps/inventory/{item.id}', headers=world.as_owner).status_code == 200


def test_an_error_keeps_its_message(client, world):
    response = client.put('/auth/me/password', headers=world.as_owner,
                          json={'data': {'current_password': 'x', 'new_password': 'short'}})
    assert response.get_json()['data']['message'].startswith('New password:')
    room = client.post(f'/camps/{world.camp.id}/room-allocations', headers=world.as_owner,
                       json={'data': {'room_id': 'none', 'registration_ids': [world.camper.id]}})
    assert room.get_json()['data']['message'] == 'Room not found'


def test_a_bed_can_be_given_up_more_than_once(client, world, room):
    """The old rule allowed only one past room per camper, so the second time failed."""
    camper = f'/camps/registrations/{world.camper.id}'
    for _ in range(2):
        assert assign(client, world, room, world.camper).status_code == 201
        assert client.post(f'{camper}/cancel', headers=world.as_owner, json={'data': {}}).status_code == 200
        assert client.post(f'{camper}/restore', headers=world.as_owner).status_code == 200
    assert RoomAllocation.query.filter_by(is_active=False).count() == 2


def test_room_and_pledge_lists_use_a_fixed_number_of_queries(client, world):
    def add():
        camper = world.add_camper()
        room = world._add(Room(hostel_name='H', room_number=camper.camper_code, room_gender='male',
                               room_capacity=2, camp_id=world.camp.id))
        assert assign(client, world, room, camper).status_code == 201
        body = {'data': {'camper_id': camper.id, 'amount': 5, 'status': 'pending'}}
        made = client.post(f'/camps/{world.camp.id}/pledges', headers=world.as_owner, json=body)
        assert made.status_code == 201, made.get_json()

    def count_queries(page):
        seen = []
        listen = lambda *args: seen.append(args[2])  # noqa: E731
        db.event.listen(db.engine, 'before_cursor_execute', listen)
        rows = client.get(f'/camps/{world.camp.id}/{page}', headers=world.as_owner).get_json()['data']
        db.event.remove(db.engine, 'before_cursor_execute', listen)
        assert rows
        return len(seen)
    add()
    few = {page: count_queries(page) for page in ('rooms', 'room-allocations', 'pledges')}
    for _ in range(6):
        add()
    assert {page: count_queries(page) for page in few} == few
