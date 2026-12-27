"""The days of the camp: finding people, arriving, meals, bulk rooms, program and overview."""

from datetime import date, datetime

import pytest

from app.camp.camper_lookup import camper_from_text
from app.camp.models import Food, FoodAllocation, Room
from app.extensions import db


@pytest.fixture
def api(client, world):
    """Calls a camp route as the manager and returns (status, data)."""
    def call(method, path, query=None, headers=None, **data):
        response = client.open(f'/camps/{world.camp.id}{path}', method=method, query_string=query,
                               headers=headers or world.as_owner, json={'data': data} if data else None)
        return response.status_code, response.get_json()['data']
    return call


def meal(world, name='Rice', quantity=9, category='lunch', day=None):
    return world._add(Food(name=name, quantity=quantity, vendor='V', category=category, camp_id=world.camp.id,
                           date=day or datetime(2027, 1, 5, 12)))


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


def test_the_desk_finds_people_by_name_phone_or_code(world, api):
    kofi = world.add_camper(surname='Kofi', middle_name='Nana', last_name='Boateng', phone_number='+233551234567')
    for text in ('kofi', 'Boateng Kofi', 'nana', '0551234567', '4567', kofi.camper_code):
        assert [row['id'] for row in api('GET', '/desk', {'q': text})[1]] == [kofi.id], text
    for text in ('100%', '_', 'https://camp.example/unknown', '{"camperId": "x"}'):
        assert api('GET', '/desk', {'q': text})[1] == [], text


def test_the_list_filters_and_pages(client, world, api):
    arrived = world.add_camper(has_checked_in=True, owes='0')
    for query, expected in (
        ({'checked_in': 'true'}, [arrived.id]), ({'checked_in': 'false'}, [world.camper.id]),
        ({'payment': 'owing'}, [world.camper.id]), ({'payment': 'paid'}, [arrived.id]),
        ({'has_room': 'true'}, []), ({'status': 'cancelled'}, []), ({'per_page': 1}, [arrived.id]),
        ({'per_page': 1, 'page': 2}, [world.camper.id]), ({'q': 'ama', 'church_id': 'none'}, []),
    ):
        assert [row['id'] for row in api('GET', '/registrations', query)[1]] == expected, query
    assert api('GET', '/registrations', {'per_page': 100000})[0] == 422


def test_listing_many_campers_uses_a_fixed_number_of_queries(client, world, api):
    def count_queries():
        seen = []
        listen = lambda *args: seen.append(args[2])  # noqa: E731
        db.event.listen(db.engine, 'before_cursor_execute', listen)
        api('GET', '/registrations', {'per_page': 100})
        db.event.remove(db.engine, 'before_cursor_execute', listen)
        return len(seen)
    few = count_queries()
    for _ in range(15):
        world.add_camper()
    assert count_queries() == few


# --- Arriving -------------------------------------------------------------------------

def test_checking_in_records_when_and_who_and_can_be_undone(client, world, api):
    gate = world.worker(job='gate')
    from tests.conftest import signed_in_as
    path = f'/camps/registrations/{world.camper.id}/checkin'

    def check(arrived):
        return client.patch(path, headers=signed_in_as(gate), json={'data': {'has_checked_in': arrived}}).get_json()['data']
    first = check(True)
    assert first['has_checked_in'] and first['checked_in_by_name'] == gate.full_name
    assert check(True)['checked_in_at'] == first['checked_in_at'], 'a second scan keeps the first time'
    assert check(False)['checked_in_at'] is None
    assert [note['action'] for note in api('GET', '/history')[1]] == ['camper.check_out', 'camper.check_in']


def test_a_camp_can_choose_to_check_in_paid_campers_only(client, world):
    client.put(f'/camps/{world.camp.id}', headers=world.as_owner, json={'data': {'allow_unpaid_checkin': False}})
    path = f'/camps/registrations/{world.camper.id}/checkin'
    refused = client.patch(path, headers=world.as_owner, json={'data': {'has_checked_in': True}})
    assert refused.status_code == 409 and '100.00' in refused.get_json()['data']['message']
    paid = world.add_camper(owes='0')
    path = f'/camps/registrations/{paid.id}/checkin'
    assert client.patch(path, headers=world.as_owner, json={'data': {'has_checked_in': True}}).status_code == 200


def test_a_late_camper_can_be_added_at_the_desk_but_not_past_the_places(world, api, outbox):
    world.camp.registration_deadline = datetime(2020, 1, 1)
    world.camp.capacity = 2
    db.session.commit()
    body = {'surname': 'Late', 'last_name': 'Comer', 'age': 30, 'sex': 'male', 'phone_number': '0201112222',
            'emergency_contact_name': 'Abena', 'emergency_contact_phone': '0200000002',
            'church_id': world.church.id, 'category_id': world.category.id}
    assert api('POST', '/registrations', **body)[0] == 201 and len(outbox) == 1
    assert api('POST', '/registrations', **{**body, 'surname': 'Later'})[0] == 409


def test_moving_someone_to_another_category_changes_what_they_owe(client, world, api):
    from app.camp.models import Category
    child = world._add(Category(name='Child', discount_amount=60, camp_id=world.camp.id))
    url = f'/camps/registrations/{world.camper.id}'
    changed = client.put(url, headers=world.as_owner, json={'data': {'category_id': child.id}}).get_json()['data']
    assert (changed['total_amount'], changed['category_name']) == (40, 'Child')
    note = api('GET', '/history')[1][0]
    assert (note['before']['category'], note['after']['category']) == ('Adult', 'Child')


# --- Meals ----------------------------------------------------------------------------

def test_every_plate_can_be_served_one_at_a_time(world, api):
    food = meal(world, quantity=4)
    answers = [api('POST', '/meals/serve', food_id=food.id, text=world.add_camper().camper_code)[1]
               for _ in range(5)]
    assert [answer['result'] for answer in answers] == ['served'] * 4 + ['none_left']
    assert [answer['left'] for answer in answers] == [3, 2, 1, 0, 0]
    assert food.quantity == 4 and FoodAllocation.query.count() == 4
    assert api('GET', '/meals')[1][0]['served'] == 4


def test_a_camper_gets_one_plate_at_each_sitting(world, api):
    rice, banku = meal(world), meal(world, 'Banku')
    supper, tomorrow = meal(world, category='supper'), meal(world, day=datetime(2027, 1, 6, 12))

    def serve(food):
        return api('POST', '/meals/serve', food_id=food.id, text=world.camper.camper_code)[1]['result']
    assert [serve(food) for food in (rice, rice, banku, supper, tomorrow)] == [
        'served', 'already_served', 'already_served', 'served', 'served']
    world.camp.plates_per_camper = 2
    db.session.commit()
    assert [serve(banku), serve(banku)] == ['served', 'already_served']


def test_strangers_and_cancelled_campers_are_not_served(world, other_world, api):
    food = meal(world)
    world.camper.status = 'cancelled'
    db.session.commit()

    def serve(text):
        return api('POST', '/meals/serve', food_id=food.id, text=text)[1]['result']
    assert serve(world.camper.camper_code) == 'not_registered'
    assert serve(other_world.camper.camper_code) == 'unknown'
    assert api('POST', '/meals/serve', food_id=meal(other_world).id, text='x')[0] == 404


def test_a_plate_served_by_mistake_can_be_taken_back(client, world, api):
    food = meal(world)
    api('POST', '/meals/serve', food_id=food.id, text=world.camper.camper_code)
    (plate,) = api('GET', f'/meals/{food.id}/served')[1]
    assert plate['camper_code'] == world.camper.camper_code
    assert client.delete(f"/camps/food-allocations/{plate['id']}", headers=world.as_owner).status_code == 200
    assert api('GET', '/meals')[1][0]['left'] == 9


# --- Rooms ----------------------------------------------------------------------------

def test_many_rooms_are_previewed_then_added_without_repeats(world, api):
    world._add(Room(hostel_name='Hall A', room_number='1', room_gender='male', room_capacity=4, camp_id=world.camp.id))
    rows = [{'hostel_name': name, 'room_number': number, 'room_gender': 'male', 'room_capacity': 4}
            for name, number in (('hall a', '1'), ('Hall A', '2'), ('Hall A', '2'), ('Hall A', '3'))]
    status, shown = api('POST', '/rooms/batch', rooms=rows, preview=True)
    assert (status, len(shown['new']), len(shown['repeated']), shown['beds']) == (200, 2, 2, 8)
    assert Room.query.count() == 1
    api('POST', '/rooms/batch', rooms=rows)
    assert Room.query.count() == 3
    bad = {**rows[0], 'room_capacity': 0}
    assert api('POST', '/rooms/batch', rooms=[bad])[0] == 422


# --- Program --------------------------------------------------------------------------

def session(**changes):
    return {'title': 'Morning prayer', 'kind': 'service', 'venue': 'Chapel',
            'starts_at': '2027-01-05T06:00:00', 'ends_at': '2027-01-05T07:00:00', **changes}


def test_the_program_is_kept_by_managers_and_open_to_everyone(client, world, other_world, api):
    late = api('POST', '/program', **session(title='Night', starts_at='2027-01-05T20:00:00', ends_at='2027-01-05T21:00:00'))[1]
    api('POST', '/program', **session())
    shown = client.get(f'/register/{world.link.link_token}/program').get_json()['data']['sessions']
    assert [(one['title'], one['starts_at'][11:16]) for one in shown] == [('Morning prayer', '06:00'), ('Night', '20:00')]
    assert api('PUT', f"/program/{late['id']}", ends_at='2027-01-05T19:00:00')[0] == 400
    assert api('PUT', f"/program/{late['id']}", venue='Field')[1]['venue'] == 'Field'
    assert api('POST', '/program', headers=world.staff('registrations'), **session())[0] == 403
    elsewhere = f"/camps/{other_world.camp.id}/program/{late['id']}"
    assert client.delete(elsewhere, headers=other_world.as_owner).status_code == 404
    assert api('DELETE', f"/program/{late['id']}")[0] == 200


def test_a_session_must_end_after_it_starts(api):
    assert api('POST', '/program', **session(ends_at='2027-01-05T06:00:00'))[0] == 400


# --- Overview -------------------------------------------------------------------------

def test_the_overview_adds_up(world, api):
    world.camp.start_date, world.camp.end_date = date(2027, 1, 5), date(2027, 1, 8)
    world.camp.capacity = 10
    db.session.commit()
    room = world._add(Room(hostel_name='A', room_number='1', room_gender='male', room_capacity=3, extra_beds=1,
                           camp_id=world.camp.id))
    second = world.add_camper(owes='50', has_checked_in=True)
    world.add_camper(status='pending')
    api('POST', '/room-allocations', room_id=room.id, registration_ids=[second.id])
    api('POST', '/payments', amount=80, payment_channel='cash', registration_ids=[second.id])
    meal(world), meal(world, day=datetime(2027, 1, 6, 12))
    api('POST', '/program', **session())
    shown = api('GET', '/overview')[1]
    numbers = {name: shown[name] for name in (
        'registered', 'places_left', 'checked_in', 'pending', 'waiting', 'churches', 'without_room', 'beds')}
    assert numbers == {'registered': 2, 'places_left': 7, 'checked_in': 1, 'pending': 1, 'waiting': 0,
                       'churches': 1, 'without_room': 1, 'beds': 4}
    assert shown['money'] == {'expected': 150, 'received': 80, 'owing': 100, 'campers_owing': 1}
    assert len(shown['meals']) == 1 and len(shown['sessions']) == 1 and len(shown['newest']) == 2


def test_a_camper_sees_their_room_status_and_program(client, world, api):
    from app.camp.camper_session import camper_token
    room = world._add(Room(hostel_name='A', room_number='1', room_gender='male', room_capacity=3, camp_id=world.camp.id))
    api('POST', '/room-allocations', room_id=room.id, registration_ids=[world.camper.id])
    api('POST', '/program', **session())
    headers = {'Authorization': f'Bearer {camper_token(world.camper)}'}
    mine = client.get(f'/register/registration/{world.camper.id}', headers=headers).get_json()['data']
    assert mine['room'] == 'A, Room 1' and mine['status'] == 'registered'
    assert mine['program'][0]['title'] == 'Morning prayer'
