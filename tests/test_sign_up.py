"""Signing up: links, groups, approval, a full camp, the waitlist and cancelling."""

import threading
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.camp.models import Category, CustomField, Registration, Room, RoomAllocation
from app.camp.people_models import RegistrationGroup, WaitlistEntry
from app.camp.sign_up import places_left
from app.extensions import db


def person(world, **changes):
    return {
        'surname': 'Esi', 'last_name': 'Owusu', 'age': 15, 'sex': 'female', 'phone_number': '0200000001',
        'emergency_contact_name': 'Abena', 'emergency_contact_phone': '0200000002',
        'church_id': world.church.id, 'category_id': world.category.id, **changes,
    }


@pytest.fixture
def join(client, world):
    """Sends the sign-up form and returns (status, data)."""
    def send(*people, door=None, **extra):
        people = people or (person(world),)
        response = client.post(f'/register/{door or world.link.link_token}',
                               json={'data': {'people': list(people), **extra}})
        return response.status_code, response.get_json()['data']
    return send


@pytest.fixture
def staff(client, world):
    def call(method, path, **data):
        response = client.open(f'/camps{path}', method=method, headers=world.as_owner,
                               json={'data': data} if method != 'GET' else None)
        return response.status_code, response.get_json()['data']
    return call


def form(client, world, query=''):
    return client.get(f'/register/{world.link.link_token}{query}').get_json()['data']


def fill_camp(world):
    world.camp.capacity = Registration.query.count()
    db.session.commit()


def newest():
    return Registration.query.filter_by(surname='Esi').order_by(Registration.created_at.desc()).first()


def texts(outbox):
    return [(args[1], args[2]) for name, args in outbox if name == 'send_sms_threaded']


# --- One person -----------------------------------------------------------------------

def test_signing_up_gives_a_code_that_works_and_a_text(client, world, join, outbox):
    status, answer = join()
    (camper,) = answer['campers']
    assert status == 201 and answer['total_amount'] == 100
    assert newest().camper_code == camper['camper_code']
    ((phone, text),) = texts(outbox)
    assert phone == '0200000001' and camper['camper_code'] in text
    listed = client.get(f'/camps/{world.camp.id}/registrations', headers=world.as_owner).get_json()
    assert listed['pagination']['total'] == 2


@pytest.mark.parametrize('changes, price', [
    ({'discount_amount': 30}, 70), ({'discount_percentage': 33.33}, 66.67), ({'discount_amount': 500}, 0),
])
def test_the_price_follows_the_category(world, join, changes, price):
    category = world._add(Category(name='Child', camp_id=world.camp.id, **changes))
    world.link.allowed_categories = [category.id]
    db.session.commit()
    assert join(person(world, category_id=category.id))[1]['total_amount'] == price
    assert newest().has_paid is (price == 0)


def test_a_link_can_have_its_own_fee(client, world, join):
    world.link.fee = Decimal('40')
    db.session.commit()
    assert form(client, world)['categories'][0]['price'] == '40.00'
    assert join()[1]['total_amount'] == 40


def test_a_link_can_ask_only_some_questions(client, world, join):
    wanted = world._add(CustomField(field_name='Size', field_type='text', is_required=True, camp_id=world.camp.id))
    world.field.is_required = True
    world.link.question_ids = [wanted.id]
    db.session.commit()
    assert [question['field_name'] for question in form(client, world)['questions']] == ['Size']
    status, answer = join()
    assert status == 400 and 'Size' in answer['message']
    assert join(person(world, custom_field_responses={wanted.id: 'M'}))[0] == 201


def test_a_link_only_takes_its_own_categories_and_this_organisations_churches(world, other_world, join):
    other = world._add(Category(name='Staff', camp_id=world.camp.id))
    assert join(person(world, category_id=other.id))[0] == 400
    assert join(person(world, church_id=other_world.church.id))[0] == 400
    assert join(person(world, category_id=other.id), door=world.camp.id)[0] == 201


def test_the_same_person_cannot_sign_up_twice_but_a_family_can_share_a_phone(world, join):
    assert join()[0] == 201
    status, answer = join(person(world, surname=' ESI ', phone_number='+233200000001'))
    assert status == 409 and 'Esi' not in answer['message']
    assert join(person(world, surname='Kwame'))[0] == 201


def test_an_unknown_link_is_not_found(client):
    assert client.get('/register/nothing').status_code == 404


# --- Closed and full ------------------------------------------------------------------

@pytest.mark.parametrize('close', [
    lambda w: setattr(w.camp, 'registration_deadline', datetime.now(timezone.utc) - timedelta(days=1)),
    lambda w: setattr(w.camp, 'is_active', False),
    lambda w: setattr(w.link, 'is_active', False),
    lambda w: setattr(w.link, 'expires_at', datetime.now(timezone.utc) - timedelta(days=1)),
], ids=['deadline', 'camp closed', 'link off', 'link expired'])
def test_a_closed_camp_says_so_before_the_form(client, world, join, close):
    close(world)
    db.session.commit()
    assert form(client, world)['state'] == 'closed'
    status, answer = join()
    assert (status, answer['code']) == (409, 'CLOSED')
    assert client.post(f'/register/{world.link.link_token}/waitlist',
                       json={'data': {'name': 'Esi', 'phone': '0200000001'}}).status_code == 409


def test_a_full_camp_and_a_full_link_say_so_before_the_form(client, world, join):
    world.link.usage_limit = 1
    db.session.commit()
    assert form(client, world)['state'] == 'open'
    join()
    assert form(client, world)['state'] == 'full'
    world.link.usage_limit = None
    fill_camp(world)
    assert form(client, world)['state'] == 'full'
    assert join(person(world, surname='Yaw'))[1]['code'] == 'FULL'


def test_two_people_cannot_take_the_last_place(client, world):
    if db.engine.dialect.name == 'sqlite':
        pytest.skip('SQLite has no row locks; run with TEST_DATABASE_URI on Postgres')
    world.camp.capacity = 2
    db.session.commit()
    url, people = f'/register/{world.link.link_token}', [person(world, surname=f'P{n}') for n in range(4)]
    answers = []
    threads = [threading.Thread(target=lambda one=one: answers.append(
        client.application.test_client().post(url, json={'data': {'people': [one]}}).status_code
    )) for one in people]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    db.session.expire_all()
    assert Registration.query.count() == 2, answers


# --- Groups ---------------------------------------------------------------------------

def test_a_family_signs_up_with_one_payer(client, world, join, staff, outbox):
    status, answer = join(person(world), person(world, surname='Kwame'),
                          group_name='Owusu family', payer_name='Abena', payer_phone='0200000009')
    assert status == 201 and answer['total_amount'] == 200
    assert '0200000009' in [phone for phone, _ in texts(outbox)]
    group = client.get(f'/camps/{world.camp.id}/groups', headers=world.as_owner).get_json()['data'][0]
    assert (group['name'], len(group['members']), group['outstanding_balance']) == ('Owusu family', 2, 200)
    staff('POST', f'/{world.camp.id}/payments', amount=50, payment_channel='cash',
          registration_ids=[member['id'] for member in group['members']])
    group = client.get(f'/camps/{world.camp.id}/groups', headers=world.as_owner).get_json()['data'][0]
    assert group['outstanding_balance'] == 150


def test_a_group_needs_a_payer_and_gets_in_together_or_not_at_all(world, join):
    both = (person(world), person(world, surname='Kwame'))
    assert join(*both)[0] == 400
    world.camp.capacity = 2
    db.session.commit()
    status, answer = join(*both, payer_name='Abena', payer_phone='0200000009')
    assert status == 409 and 'Only 1 place is left' in answer['message']
    twins = (person(world), person(world))
    world.camp.capacity = 9
    db.session.commit()
    assert join(*twins, payer_name='Abena', payer_phone='0200000009')[0] == 409
    assert Registration.query.count() == 1 and RegistrationGroup.query.count() == 0


# --- Approval -------------------------------------------------------------------------

def test_a_link_can_need_approval(client, world, join, staff, outbox):
    world.link.requires_approval = True
    db.session.commit()
    (camper,) = join()[1]['campers']
    assert camper['status'] == 'pending' and camper['camper_code'] is None
    assert newest().camper_code not in texts(outbox)[0][1]
    path = f'/registrations/{newest().id}'
    assert staff('PATCH', f'{path}/checkin', has_checked_in=True)[0] == 409
    overview = staff('GET', f'/{world.camp.id}/overview')[1]
    assert (overview['pending'], overview['registered']) == (1, 1)
    assert staff('POST', f'{path}/approve')[1]['status'] == 'registered'
    assert newest().camper_code in texts(outbox)[-1][1]
    assert staff('POST', f'{path}/approve')[0] == 409


# --- Cancelling -----------------------------------------------------------------------

def test_cancelling_frees_the_place_and_bed_but_keeps_the_record(client, world, staff):
    room = world._add(Room(hostel_name='A', room_number='1', room_gender='male', room_capacity=1, camp_id=world.camp.id))
    staff('POST', f'/{world.camp.id}/room-allocations', room_id=room.id, registration_ids=[world.camper.id])
    fill_camp(world)
    path = f'/registrations/{world.camper.id}'
    status, camper = staff('POST', f'{path}/cancel', reason='Moved away')
    assert status == 200 and camper['status'] == 'cancelled' and camper['room'] is None
    assert places_left(world.camp) == 1 and RoomAllocation.query.filter_by(is_active=True).count() == 0
    report = client.get(f'/camps/{world.camp.id}/report', headers=world.as_owner).get_json()['data']
    assert report['summary']['total_registered'] == 0
    assert staff('POST', f'/{world.camp.id}/payments', amount=5, payment_channel='cash',
                 registration_ids=[world.camper.id])[0] == 400
    assert staff('POST', f'{path}/restore')[1]['status'] == 'registered'
    assert staff('POST', f'{path}/restore')[0] == 409


def test_someone_cannot_be_restored_into_a_full_camp(world, join, staff):
    fill_camp(world)
    path = f'/registrations/{world.camper.id}'
    staff('POST', f'{path}/cancel')
    assert join()[0] == 201
    assert staff('POST', f'{path}/restore')[0] == 409


# --- Waitlist -------------------------------------------------------------------------

@pytest.fixture
def waiting(client, world):
    fill_camp(world)
    url = f'/register/{world.link.link_token}/waitlist'
    for _ in range(2):  # joining twice keeps one place in line
        assert client.post(url, json={'data': {'name': 'Esi', 'phone': '020 000 0001'}}).status_code == 201
    return WaitlistEntry.query.one()


def test_an_offer_holds_one_place_for_that_person_only(client, world, join, staff, waiting, outbox):
    offer_path = f'/{world.camp.id}/waitlist/{waiting.id}/offer'
    assert staff('POST', offer_path)[0] == 409, 'nothing is free yet'
    staff('POST', f'/registrations/{world.camper.id}/cancel')
    assert staff('POST', offer_path)[1]['status'] == 'offered'
    assert staff('POST', offer_path)[0] == 409, 'already offered'
    db.session.refresh(waiting)
    phone, text = texts(outbox)[-1]
    assert phone == '0200000001' and f'/register/{world.link.link_token}?offer={waiting.offer_token}' in text
    assert form(client, world)['state'] == 'full'
    assert form(client, world, f'?offer={waiting.offer_token}')['state'] == 'open'
    assert join(person(world, surname='Yaw'))[0] == 409
    assert join(offer=waiting.offer_token)[0] == 201
    assert join(person(world, surname='Yaw'), offer=waiting.offer_token)[0] == 409
    assert staff('GET', f'/{world.camp.id}/waitlist')[1] == []


def test_an_unused_offer_runs_out_and_can_be_made_again(world, join, staff, waiting):
    staff('POST', f'/registrations/{world.camper.id}/cancel')
    staff('POST', f'/{world.camp.id}/waitlist/{waiting.id}/offer')
    db.session.refresh(waiting)
    token, waiting.offer_expires_at = waiting.offer_token, datetime.now(timezone.utc) - timedelta(minutes=1)
    db.session.commit()
    assert places_left(world.camp) == 1
    assert join(offer=token)[0] == 409
    assert staff('GET', f'/{world.camp.id}/waitlist')[1][0]['status'] == 'expired'
    assert staff('POST', f'/{world.camp.id}/waitlist/{waiting.id}/offer')[0] == 200


def test_someone_can_be_taken_off_the_waitlist_by_their_own_camp_only(client, world, other_world, staff, waiting):
    elsewhere = f'/camps/{other_world.camp.id}/waitlist/{waiting.id}'
    assert client.delete(elsewhere, headers=other_world.as_owner).status_code == 404
    assert staff('DELETE', f'/{world.camp.id}/waitlist/{waiting.id}')[0] == 200
    assert WaitlistEntry.query.count() == 0


# --- Closing dates of links ------------------------------------------------------------

def save_link(client, world, closes, link=None):
    """Send a closing date the way the page does: a day and time without a zone."""
    data = {'name': 'Workers', 'allowed_categories': [world.category.id], 'expires_at': closes}
    if link:
        return client.put(f'/camps/registration-links/{link.id}', headers=world.as_owner, json={'data': data})
    return client.post(f'/camps/{world.camp.id}/registration-links', headers=world.as_owner, json={'data': data})


@pytest.mark.parametrize('zone', ['', 'Z', '+00:00'])
def test_a_link_can_have_a_closing_date(client, world, zone):
    assert save_link(client, world, f'2099-12-20T23:59:00{zone}').status_code == 201
    assert save_link(client, world, f'2099-12-21T23:59:00{zone}', world.link).status_code == 200
    db.session.refresh(world.link)
    assert world.link.expires_at == datetime(2099, 12, 21, 23, 59)


def test_a_new_closing_date_must_be_in_the_future(client, world):
    assert save_link(client, world, '2001-01-01T23:59:00').status_code == 400
    assert save_link(client, world, '2001-01-01T23:59:00', world.link).status_code == 400


def test_a_link_that_has_closed_can_still_be_renamed(client, world):
    world.link.expires_at = datetime(2001, 1, 1, 23, 59)
    db.session.commit()
    assert save_link(client, world, '2001-01-01T23:59:00', world.link).status_code == 200
    db.session.refresh(world.link)
    assert world.link.name == 'Workers'
