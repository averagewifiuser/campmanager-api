"""How a camper proves who they are, and what that opens."""

import re
from datetime import date, timedelta

import pytest

from app.camp import camper_session
from app._shared.one_time_code import MAX_WRONG_TRIES
from app.camp.camper_session import find_by_camper_code
from app.camp.models import Registration
from app.extensions import db, limiter


def ask(client, code):
    return client.post('/register/otp/request', json={'data': {'camper_code': code}})


def answer(client, camper_code, code):
    body = {'data': {'camper_code': camper_code, 'otp_code': code}}
    return client.post('/register/otp/verify', json=body)


def code_from(outbox):
    texts = [args[2] for name, args in outbox if name == 'send_sms_threaded']
    return re.search(r'is (\d{6})\.', texts[-1]).group(1)


def sign_in(client, camper, outbox):
    ask(client, camper.camper_code)
    data = answer(client, camper.camper_code, code_from(outbox)).get_json()['data']
    return data, {'Authorization': f"Bearer {data['access_token']}"}


def wind_back(camper, **delta):
    """Pretend the code was sent earlier."""
    camper.otp_sent_at -= timedelta(**delta)
    camper.otp_expires_at -= timedelta(**delta)
    db.session.commit()


def test_the_right_code_opens_the_campers_record(client, world, outbox):
    data, headers = sign_in(client, world.camper, outbox)
    assert data['id'] == world.camper.id
    assert data['camp']['name'] == 'home'
    assert client.get(f'/register/registration/{world.camper.id}', headers=headers).status_code == 200


def test_asking_gives_the_same_answer_for_right_and_wrong_camper_codes(client, world, outbox):
    known, unknown = ask(client, world.camper.camper_code), ask(client, 'NOPE00')
    assert known.status_code == unknown.status_code == 200
    assert known.get_json() == unknown.get_json()
    assert world.camper.surname not in known.get_data(as_text=True)


def test_the_code_is_not_stored_as_it_was_sent(client, world, outbox):
    ask(client, world.camper.camper_code)
    code = code_from(outbox)
    assert world.camper.otp_code is None
    assert code not in world.camper.otp_hash


def test_a_code_works_once(client, world, outbox):
    ask(client, world.camper.camper_code)
    code = code_from(outbox)
    assert answer(client, world.camper.camper_code, code).status_code == 200
    assert answer(client, world.camper.camper_code, code).status_code == 400


def test_a_code_stops_working_after_ten_minutes(client, world, outbox):
    ask(client, world.camper.camper_code)
    wind_back(world.camper, minutes=10, seconds=1)
    assert answer(client, world.camper.camper_code, code_from(outbox)).status_code == 400


def test_five_wrong_tries_lock_the_code(client, world, outbox):
    ask(client, world.camper.camper_code)
    right = code_from(outbox)
    wrong = '000000' if right != '000000' else '111111'
    for _ in range(MAX_WRONG_TRIES):
        assert answer(client, world.camper.camper_code, wrong).status_code == 400
    assert answer(client, world.camper.camper_code, right).status_code == 400


def test_a_second_code_is_not_sent_within_a_minute(client, world, outbox):
    ask(client, world.camper.camper_code)
    sent = len(outbox)
    ask(client, world.camper.camper_code)
    assert len(outbox) == sent
    wind_back(world.camper, seconds=61)
    ask(client, world.camper.camper_code)
    assert len(outbox) == sent * 2


def test_a_code_never_asked_for_is_refused(client, world):
    assert answer(client, world.camper.camper_code, '').status_code == 422
    assert answer(client, world.camper.camper_code, '123456').status_code == 400


def test_the_same_camper_code_in_two_camps_means_the_camp_that_is_still_on(world, other_world):
    world.camper.camper_code = other_world.camper.camper_code = 'ABC123'
    world.camp.start_date, world.camp.end_date = date(2020, 1, 1), date(2020, 1, 5)
    db.session.commit()
    assert find_by_camper_code('abc123 ').id == other_world.camper.id
    assert find_by_camper_code('ABC123', world.camp.id).id == world.camper.id


def test_a_camper_opens_only_their_own_record(client, world, outbox):
    sibling = world.add_camper()
    _, headers = sign_in(client, world.camper, outbox)
    for path in ('', '/form', '/qr-code'):
        assert client.get(f'/register/registration/{sibling.id}{path}', headers=headers).status_code == 404
    assert client.put(f'/register/registration/{sibling.id}', headers=headers,
                      json={'data': {'surname': 'X'}}).status_code == 404


def test_a_camper_cannot_change_payment_arrival_or_price(client, world, outbox):
    _, headers = sign_in(client, world.camper, outbox)
    cheaper = world._add(type(world.category)(name='Free', discount_percentage=100, camp_id=world.camp.id))
    response = client.put(f'/register/registration/{world.camper.id}', headers=headers, json={'data': {
        'surname': 'Akosua', 'sex': 'female', 'has_paid': True, 'has_checked_in': True,
        'total_amount': 0, 'category_id': cheaper.id,
    }})
    assert response.status_code == 200
    db.session.refresh(world.camper)
    assert (world.camper.surname, world.camper.sex) == ('Akosua', 'female')
    assert not world.camper.has_paid and not world.camper.has_checked_in
    assert world.camper.total_amount == 100
    assert world.camper.category_id == world.category.id


def test_a_camper_can_open_the_form_and_their_qr_code(client, world, outbox):
    _, headers = sign_in(client, world.camper, outbox)
    base = f'/register/registration/{world.camper.id}'
    form = client.get(f'{base}/form', headers=headers).get_json()['data']
    assert [church['name'] for church in form['churches']] == ['home Church']
    assert client.get(f'{base}/qr-code', headers=headers).get_json()['data']['qr_code_base64']


def test_a_camper_is_not_told_which_staff_member_took_the_money(client, world, outbox):
    client.post(f'/camps/{world.camp.id}/payments', headers=world.as_owner, json={'data': {
        'amount': 40, 'payment_channel': 'cash', 'registration_ids': [world.camper.id]}})
    data, _ = sign_in(client, world.camper, outbox)
    assert data['payments'][0]['amount'] == 40
    assert 'recorded_by' not in data['payments'][0]
    assert data['outstanding_balance'] == 60


def test_a_camper_token_lasts_two_hours(world, app):
    from flask_jwt_extended import decode_token
    claims = decode_token(camper_session.camper_token(world.camper))
    assert claims['exp'] - claims['iat'] == 2 * 60 * 60


@pytest.fixture
def limits_on(monkeypatch):
    monkeypatch.setattr(limiter, 'enabled', True)
    limiter.reset()
    yield
    limiter.reset()


def test_guessing_camper_codes_is_slowed_down(client, world, limits_on):
    answers = [ask(client, f'BAD{number:03d}').status_code for number in range(11)]
    assert answers == [200] * 10 + [429]


def test_guessing_passwords_is_slowed_down(client, world, limits_on):
    body = {'data': {'email': 'a@example.com', 'password': 'wrong'}}
    answers = [client.post('/auth/login', json=body).status_code for _ in range(21)]
    assert answers == [401] * 20 + [429]


def test_staff_pages_are_not_limited(client, world, limits_on):
    answers = {client.get('/camps', headers=world.as_owner).status_code for _ in range(70)}
    assert answers == {200}


def test_new_camper_codes_are_unlike_any_other(world):
    from app.camp.services import RegistrationService
    code = RegistrationService()._new_camper_code()
    assert re.fullmatch(r'[A-Z]{3}\d{3}', code)
    assert Registration.query.filter_by(camper_code=code).first() is None
