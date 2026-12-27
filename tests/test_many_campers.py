"""Doing things for a camp of a thousand: finding, arriving and rooms for many people at once."""

import threading
import time

import pytest

from app.camp.models import Church, FoodAllocation, Food, Payment, Room, RoomAllocation
from app.camp.people_models import RegistrationGroup
from app.camp.room_fill import in_order
from app.extensions import db


@pytest.fixture
def api(client, world):
    """Calls a camp route as the manager and returns (status, whole answer)."""
    def call(method, path, query=None, headers=None, **data):
        response = client.open(f'/camps/{world.camp.id}{path}', method=method, query_string=query,
                               headers=headers or world.as_owner, json={'data': data} if data else None)
        return response.status_code, response.get_json()
    return call


def add_room(world, number, beds=2, sex='male', hostel='A', **more):
    return world._add(Room(hostel_name=hostel, room_number=str(number), room_gender=sex, room_capacity=beds,
                           camp_id=world.camp.id, **more))


def add_church(world, name):
    return world._add(Church(name=name, organisation_id=world.organisation.id))


def queries_used(work):
    seen = []
    listen = lambda *args: seen.append(args[2])  # noqa: E731
    db.event.listen(db.engine, 'before_cursor_execute', listen)
    work()
    db.event.remove(db.engine, 'before_cursor_execute', listen)
    return len(seen)


# --- Finding --------------------------------------------------------------------------

def test_the_desk_says_how_many_match_and_every_one_can_be_reached(world, api):
    for number in range(38):
        world.add_camper(surname=f'Esi{number}')
    status, first = api('GET', '/desk', {'q': 'mensah'})
    assert status == 200 and first['pagination']['total'] == 39
    second = api('GET', '/desk', {'q': 'mensah', 'page': 2})[1]
    assert len({row['id'] for row in first['data'] + second['data']}) == 39


def test_the_desk_puts_people_still_to_come_first(world, api):
    waiting = world.add_camper(last_name='Mensah-Zed')
    world.camper.has_checked_in = True
    db.session.commit()
    assert [row['id'] for row in api('GET', '/desk', {'q': 'mensah'})[1]['data']] == [waiting.id, world.camper.id]


def test_the_desk_can_look_in_one_church(world, api):
    bethel = add_church(world, 'Bethel')
    theirs = world.add_camper(church_id=bethel.id)
    found = api('GET', '/desk', {'q': 'mensah', 'church_id': bethel.id})[1]['data']
    assert [row['id'] for row in found] == [theirs.id]


def test_campers_can_be_listed_by_name_or_by_church(world, api):
    bethel = add_church(world, 'A Bethel')
    zed, addo = world.add_camper(last_name='Zed', church_id=bethel.id), world.add_camper(last_name='addo')

    def order(sort):
        return [row['id'] for row in api('GET', '/registrations', {'sort': sort})[1]['data']]
    assert order('name') == [addo.id, world.camper.id, zed.id]
    assert order('church') == [zed.id, addo.id, world.camper.id]
    assert order('newest') == [addo.id, zed.id, world.camper.id]
    assert api('GET', '/registrations', {'sort': 'password'})[0] == 422


def test_groups_are_found_by_name_payer_or_member_and_by_what_they_owe(world, api):
    def group(name, payer, **camper):
        made = world._add(RegistrationGroup(name=name, payer_name=payer, payer_phone='0200000001', camp_id=world.camp.id))
        world.add_camper(group_id=made.id, **camper)
        return made.id
    owes = group('The Darkos', 'Efua', surname='Yaa', last_name='Darko')
    paid = group('Tema youth', 'Kojo', surname='Kofi', last_name='Nti', owes='0')

    def found(**query):
        return {one['id'] for one in api('GET', '/groups', query)[1]['data']}
    assert found() == {owes, paid}
    assert (found(q='darkos'), found(q='KOJO'), found(q='kofi nti'), found(q='%')) == ({owes}, {paid}, {paid}, set())
    assert found(payment='owing') == {owes}


def test_plates_served_come_a_page_at_a_time(world, api):
    food = world._add(Food(name='Rice', quantity=9, vendor='V', category='lunch', camp_id=world.camp.id))
    for _ in range(3):
        world._add(FoodAllocation(food_id=food.id, registration_id=world.add_camper().id, camp_id=world.camp.id,
                                  allocated_by=world.owner.id))
    answer = api('GET', f'/meals/{food.id}/served', {'per_page': 2})[1]
    assert (len(answer['data']), answer['pagination']['total']) == (2, 3)
    assert answer['data'][0]['camper_name'] == 'Ama Mensah'


# --- Arriving -------------------------------------------------------------------------

def test_a_whole_church_is_checked_in_together_by_the_same_rules(world, api):
    world.camp.allow_unpaid_checkin = False
    paid, early = world.add_camper(owes='0', surname='Paid'), world.add_camper(owes='0', has_checked_in=True)
    pending = world.add_camper(owes='0', status='pending', surname='Pending')
    chosen = [world.camper.id, paid.id, early.id, pending.id]
    status, answer = api('POST', '/registrations/check-in', registration_ids=chosen, has_checked_in=True)
    assert status == 200 and answer['data']['changed'] == [paid.id]
    reasons = {one['name']: one['reason'] for one in answer['data']['skipped']}
    assert set(reasons) == {'Ama Mensah', 'Pending Mensah'} and '100.00' in reasons['Ama Mensah']
    db.session.expire_all()
    assert paid.has_checked_in and paid.checked_in_by == world.owner.id
    assert early.checked_in_by is None, 'someone already here keeps their first arrival'
    assert not world.camper.has_checked_in and RoomAllocation.query.count() == 0
    assert [note['action'] for note in api('GET', '/history')[1]['data']] == ['camper.check_in']


def test_a_mistaken_group_arrival_can_be_undone(world, api):
    ids = [world.camper.id, world.add_camper().id]
    for arrived in (True, False):
        answer = api('POST', '/registrations/check-in', registration_ids=ids, has_checked_in=arrived)[1]['data']
        assert set(answer['changed']) == set(ids)
    db.session.expire_all()
    assert world.camper.checked_in_at is None and not world.camper.has_checked_in


def test_nobody_from_another_camp_is_checked_in(world, other_world, api):
    ids = [world.camper.id, other_world.camper.id]
    assert api('POST', '/registrations/check-in', registration_ids=ids, has_checked_in=True)[0] == 404
    db.session.expire_all()
    assert not world.camper.has_checked_in and not other_world.camper.has_checked_in


def test_checking_in_many_does_not_ask_the_database_about_each_one(world, api):
    def check_in(number):
        ids = [world.add_camper().id for _ in range(number)]
        return queries_used(lambda: api('POST', '/registrations/check-in', registration_ids=ids, has_checked_in=True))
    # Saving sends rows in batches, so allow a little room, never one query each
    assert check_in(40) - check_in(2) < 10


def test_each_church_shows_how_far_along_it_is(world, api):
    bethel = add_church(world, 'Bethel')
    add_church(world, 'Nobody came')
    arrived = world.add_camper(church_id=bethel.id, has_checked_in=True, owes='50')
    world.add_camper(church_id=bethel.id, status='cancelled')
    paid = world.add_camper(church_id=bethel.id, owes='20')
    world._add(Payment(amount=20, payment_channel='cash', recorded_by=world.owner.id, camp_id=world.camp.id,
                       registrations=[paid]))
    world._add(RoomAllocation(room_id=add_room(world, 1).id, registration_id=arrived.id, camp_id=world.camp.id,
                              allocated_by=world.owner.id))
    rows = api('GET', '/churches/progress', headers=world.staff('check_in'))[1]['data']
    assert rows == [
        {'id': bethel.id, 'name': 'Bethel', 'registered': 2, 'arrived': 1, 'without_room': 1, 'owing': 1},
        {'id': world.church.id, 'name': 'home Church', 'registered': 1, 'arrived': 0, 'without_room': 1, 'owing': 1},
    ]


# --- Rooms ----------------------------------------------------------------------------

def test_rooms_are_counted_the_way_people_count():
    names = ['10', '2', 'B1', '1', 'A10', 'A2']
    rooms = [Room(hostel_name='H', room_number=name) for name in names]
    assert [room.room_number for room in in_order(rooms)] == ['1', '2', '10', 'A2', 'A10', 'B1']
    assert [room.hostel_name for room in in_order([Room(hostel_name=n, room_number='1') for n in ('Hostel 10', 'hostel 2')])] == ['hostel 2', 'Hostel 10']


def test_the_room_list_is_in_that_order(world, api):
    for number in (10, 2, 1):
        add_room(world, number)
    assert [room['room_number'] for room in api('GET', '/rooms')[1]['data']] == ['1', '2', '10']


def suggest(api, campers, **more):
    status, answer = api('POST', '/room-allocations/suggest', registration_ids=[one.id for one in campers], **more)
    assert status == 200, answer
    return answer['data']


def test_churches_then_ages_stay_together(world, api):
    bethel = add_church(world, 'Bethel')
    grace = add_church(world, 'Grace')
    people = [world.add_camper(surname=f'{church.name}{age}', age=age, church_id=church.id)
              for age in (30, 12, 13, 31) for church in (grace, bethel)]
    for number in (10, 1, 2, 3):
        add_room(world, number)
    plan = suggest(api, people)
    assert [[one['name'].split()[0] for one in room['campers']] for room in plan['rooms']] == [
        ['Bethel12', 'Bethel13'], ['Bethel30', 'Bethel31'], ['Grace12', 'Grace13'], ['Grace30', 'Grace31']]
    assert [room['name'] for room in plan['rooms']] == ['A, Room 1', 'A, Room 2', 'A, Room 3', 'A, Room 10']
    assert plan['left_out'] == [] and RoomAllocation.query.count() == 0, 'a suggestion saves nothing'


def test_only_rooms_that_suit_are_suggested(world, api):
    men = [world.camper] + [world.add_camper() for _ in range(3)]
    woman, other = world.add_camper(sex='female'), world.add_camper(sex='other')
    housed = world.add_camper()
    half = add_room(world, 1, beds=2)
    world._add(RoomAllocation(room_id=half.id, registration_id=housed.id, camp_id=world.camp.id, allocated_by=world.owner.id))
    add_room(world, 2, is_damaged=True)
    shared = add_room(world, 3, beds=2, sex='other')
    plan = suggest(api, men + [woman, other, housed])
    placed = {room['room_id']: {one['id'] for one in room['campers']} for room in plan['rooms']}
    # The first woman takes the shared room, so no man is put in with her
    assert len(placed[half.id]) == 1 and placed[shared.id] == {woman.id} and len(placed) == 2
    reasons = sorted(one['reason'] for one in plan['left_out'])
    assert reasons == ['Already has a room', 'Choose a room by hand'] + ['No bed is left'] * 3


def test_one_hostel_can_be_filled_on_its_own(world, api):
    add_room(world, 1)
    chosen = add_room(world, 1, hostel='B')
    assert [room['room_id'] for room in suggest(api, [world.camper], hostel_name='B')['rooms']] == [chosen.id]


def fill(api, *rooms, **more):
    return api('POST', '/room-allocations/batch', rooms=[
        {'room_id': room.id, 'registration_ids': [one.id for one in campers]} for room, campers in rooms], **more)


def test_rooms_are_filled_for_everyone_or_no_one(world, other_world, api, outbox):
    one, two, girls = add_room(world, 1), add_room(world, 2, beds=1), add_room(world, 3, sex='female')
    first, second, third = world.camper, world.add_camper(), world.add_camper()
    for rooms, reason in (
        (((one, [first]), (two, [second, third])), 'A, Room 2 has 1 free beds, and 2 campers were chosen'),
        (((one, [first]), (girls, [second])), 'A, Room 3 is for female campers, and Ama Mensah is male'),
        (((one, [first]), (two, [first])), 'Someone is on that list twice'),
        (((one, [first]), (one, [second])), 'A room is on that list twice'),
        (((one, [first, other_world.camper]),), 'One of those campers is not registered in this camp'),
    ):
        status, answer = fill(api, *rooms)
        assert (status, answer['data']['message']) == (400, reason) or (status, answer['data']['message']) == (422, reason)
        assert RoomAllocation.query.count() == 0 and outbox == [], reason
    status, answer = fill(api, (one, [first, second]), (two, [third]))
    assert (status, answer['data']['placed']) == (201, 3)
    assert len([sent for sent in outbox if sent[0] == 'send_sms_threaded']) == 3
    db.session.expire_all()
    assert not first.has_checked_in, 'a room is not an arrival'
    assert fill(api, (one, [first]))[1]['data']['message'] == 'Ama Mensah already has a room'


def test_filling_rooms_does_not_ask_the_database_about_each_camper(world, api):
    def place(number, hostel):
        ids = [world.add_camper().id for _ in range(number)]
        rooms = [{'room_id': add_room(world, 1, beds=number, hostel=hostel).id, 'registration_ids': ids}]
        return queries_used(lambda: api('POST', '/room-allocations/batch', rooms=rooms))
    assert place(40, 'B') - place(2, 'C') < 10


# --- Messages -------------------------------------------------------------------------

def test_a_thousand_messages_go_out_a_few_at_a_time(app):
    from app.integrations.threading_utils import SENDERS, ThreadedNotificationService
    service, busy, most, sent = ThreadedNotificationService(), [], [], []

    def send(number):
        busy.append(number)
        most.append(len(busy))
        time.sleep(0.002)
        busy.remove(number)
        sent.append(number)
        if number == 3:
            raise RuntimeError('one bad number does not stop the rest')
    before = threading.active_count()
    waiting = [service.execute_in_thread(send, number) for number in range(200)]
    assert threading.active_count() - before <= SENDERS
    for one in waiting:
        one.result(timeout=20)
    assert len(sent) == 200 and max(most) <= SENDERS


