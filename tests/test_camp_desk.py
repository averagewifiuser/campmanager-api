"""Campers, rooms, meals and shop: each test pins a bug that used to happen."""

from datetime import datetime, timedelta, timezone

import pytest

from app.camp.camper_lookup import camper_from_text
from app.camp.models import Category, Food, FoodAllocation, Inventory, Registration, Room, RoomAllocation
from app.extensions import db


def sign_up(client, world, **changes):
    body = {
        'surname': 'Esi', 'last_name': 'Owusu', 'age': 15, 'sex': 'female', 'phone_number': '0200000001',
        'emergency_contact_name': 'Abena', 'emergency_contact_phone': '0200000002',
        'church_id': world.church.id, 'category_id': world.category.id, **changes,
    }
    return client.post(f'/register/{world.link.link_token}', json={'data': body})


def campers(client, world, query=''):
    response = client.get(f'/camps/{world.camp.id}/registrations{query}', headers=world.as_owner)
    return [row['id'] for row in response.get_json()['data']]


# --- Registration ---------------------------------------------------------------------

def test_a_new_camper_shows_in_the_list_straight_away(client, world):
    before = campers(client, world)
    new = sign_up(client, world).get_json()['data']['id']
    assert set(campers(client, world)) == {*before, new}


def test_the_list_can_be_narrowed_to_who_has_arrived(client, world):
    arrived = world.add_camper(has_checked_in=True)
    assert campers(client, world, '?checked_in=true') == [arrived.id]
    assert campers(client, world, '?checked_in=false') == [world.camper.id]
    assert len(campers(client, world)) == 2


def test_the_form_shows_a_new_church_straight_away(client, world):
    path = f'/camps/{world.camp.id}/register'
    client.get(path)
    url = f'/organisations/{world.organisation.id}/churches'
    client.post(url, headers=world.as_owner, json={'data': {'name': 'New Church'}})
    assert 'New Church' in [church['name'] for church in client.get(path).get_json()['data']['churches']]


@pytest.mark.parametrize('discount, price', [
    ({'discount_amount': 30}, '70.00'), ({'discount_percentage': 33.33}, '66.67'), ({'discount_amount': 500}, '0.00'),
])
def test_the_price_follows_the_category(client, world, discount, price):
    category = world._add(Category(name='Child', camp_id=world.camp.id, **discount))
    world.link.allowed_categories = [category.id]
    db.session.commit()
    new = sign_up(client, world, category_id=category.id).get_json()['data']['id']
    assert str(db.session.get(Registration, new).total_amount) == price


def test_staff_can_correct_a_campers_sex_but_not_slip_in_a_payment(client, world):
    path = f'/camps/registrations/{world.camper.id}'
    response = client.put(path, headers=world.as_owner, json={'data': {'sex': 'female', 'has_paid': True}})
    assert response.status_code == 200
    db.session.refresh(world.camper)
    assert (world.camper.sex, world.camper.has_paid) == ('female', False)


def test_a_duplicate_sign_up_does_not_say_who_is_already_registered(client, world):
    sign_up(client, world, email='same@example.com')
    again = sign_up(client, world, email='same@example.com', surname='Other')
    assert again.status_code == 400
    assert 'Esi' not in again.get_data(as_text=True)


def test_the_link_check_says_whether_people_can_still_sign_up(client, world):
    path = f'/register/check/{world.link.link_token}'
    assert client.get(path).get_json()['data']['is_valid'] is True
    world.camp.registration_deadline = datetime.now(timezone.utc) - timedelta(days=1)
    db.session.commit()
    assert client.get(path).get_json()['data']['is_valid'] is False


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


def test_scanning_returns_the_camper(client, world):
    body = {'data': {'qr_data': world.camper.camper_code}}
    found = client.post('/camps/qr-code/decode', headers=world.staff('registrations'), json=body)
    assert found.get_json()['data']['registration']['outstanding_balance'] == 100
    assert client.post('/camps/qr-code/decode', headers=world.staff('inventory'), json=body).status_code == 403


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


# --- Meals ----------------------------------------------------------------------------

def serve(client, world, food, camper):
    body = {'data': {'food_id': food.id, 'registration_id': camper.id}}
    return client.post(f'/camps/{world.camp.id}/food-allocations', headers=world.as_owner, json=body)


def test_every_plate_can_be_served_one_at_a_time(client, world):
    food = world._add(Food(name='Rice', quantity=4, vendor='V', category='lunch', camp_id=world.camp.id))
    answers = [serve(client, world, food, world.add_camper()).status_code for _ in range(5)]
    assert answers == [201, 201, 201, 201, 400]
    assert food.quantity == 4
    assert FoodAllocation.query.count() == 4
    stats = client.get(f'/camps/{world.camp.id}/foods/stats', headers=world.as_owner).get_json()['data']
    assert (stats[0]['allocated_quantity'], stats[0]['available_quantity']) == (4, 0)


def test_one_lunch_per_camper_per_day(client, world):
    foods = [world._add(Food(name=name, quantity=9, vendor='V', category='lunch', camp_id=world.camp.id))
             for name in ('Rice', 'Banku')]
    assert serve(client, world, foods[0], world.camper).status_code == 201
    assert serve(client, world, foods[1], world.camper).status_code == 400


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
