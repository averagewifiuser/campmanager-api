"""Organisations: who may do what, jobs, sign-in by code, churches and settings."""

import base64
import re
from datetime import date, timedelta

import pytest

from app._shared.access import camp_grant
from app._shared.phone import normalise_phone
from app.camp.models import Camp, CampWorker, Category, Church, CustomField, Registration, Room
from app.extensions import db
from app.organisation.jobs import JOB_PERMISSIONS, PAGE_PERMISSIONS
from app.organisation.settings import contrast_with_white
from app.user.models import User
from tests.conftest import signed_in_as

PNG = base64.b64encode(b'\x89PNG\r\n\x1a\n' + b'0' * 20).decode()


@pytest.fixture
def team(client, world):
    """Calls the team routes as the manager and returns (status, data)."""
    def call(method, path='', headers=None, **data):
        url = f'/organisations/{world.organisation.id}/team{path}'
        response = client.open(url, method=method, headers=headers or world.as_owner,
                               json={'data': data} if data else None)
        return response.status_code, response.get_json()['data']
    return call


def last_code(outbox):
    return re.search(r'code is (\d{6})', outbox[-1][1][-1] if outbox[-1][0] == 'send_sms_threaded'
                     else outbox[-1][1][3]).group(1)


def sign_in(client, outbox, contact):
    asked = client.post('/auth/code/request', json={'data': {'contact': contact}})
    assert asked.status_code == 200
    body = {'data': {'contact': contact, 'code': last_code(outbox)}}
    return client.post('/auth/code/verify', json=body)


# --- Joining and signing in -----------------------------------------------------------

@pytest.mark.parametrize('typed, saved', [
    ('024 000 0000', '0240000000'), ('+233240000000', '0240000000'), ('00233-24-000-0000', '0240000000'),
    ('+447700900123', '447700900123'), ('123', None), ('', None), (None, None),
])
def test_phone_numbers_have_one_spelling(typed, saved):
    assert normalise_phone(typed) == saved


def test_a_volunteer_is_added_signs_in_with_a_code_and_sees_only_their_job(client, world, other_world, team, outbox):
    status, person = team('POST', full_name='Kojo Addo', contact='024 555 0000', job='kitchen', camp_id=world.camp.id)
    assert status == 201
    assert person['jobs'][0]['job'] == 'kitchen' and person['is_invited']
    assert '0245550000' in outbox[-1][1][1] and '/login' in outbox[-1][1][2]

    session = sign_in(client, outbox, '+233245550000').get_json()['data']
    (camp,) = session['user']['camps']
    assert (camp['id'], camp['permissions'], camp['is_manager']) == (
        world.camp.id, ['food', 'food_allocations'], False)
    headers = {'Authorization': f"Bearer {session['access_token']}"}
    assert client.get(f'/camps/{world.camp.id}/foods', headers=headers).status_code == 200
    assert client.get(f'/camps/{world.camp.id}/payments', headers=headers).status_code == 403
    assert client.get(f'/camps/{other_world.camp.id}/foods', headers=headers).status_code == 403
    assert not team('GET')[1][1]['is_invited']


def test_asking_for_a_code_does_not_say_who_is_on_a_team(client, world, outbox):
    def ask(contact):
        return client.post('/auth/code/request', json={'data': {'contact': contact}}).get_json()
    assert ask(world.owner.email) == ask('stranger@example.com')
    assert len(outbox) == 1


def test_staff_codes_work_once_and_lock(client, world, outbox):
    assert sign_in(client, outbox, world.owner.email).status_code == 200
    again = {'data': {'contact': world.owner.email, 'code': last_code(outbox)}}
    assert client.post('/auth/code/verify', json=again).status_code == 400


def test_a_phone_number_can_only_belong_to_one_person(client, world, team):
    team('POST', full_name='Kojo', contact='0245550000', job='gate', camp_id=world.camp.id)
    response = client.put('/auth/me', headers=world.as_owner, json={'data': {'phone': '+233245550000'}})
    assert response.status_code == 409


def test_someone_must_keep_a_way_to_sign_in(client, world):
    response = client.put('/auth/me', headers=world.as_owner, json={'data': {'email': None}})
    assert response.status_code == 400
    db.session.expire_all()
    assert world.owner.email


def test_a_first_password_needs_no_old_one_but_a_change_does(client, world):
    def set_password(**data):
        return client.put('/auth/me/password', headers=world.as_owner, json={'data': data}).status_code
    assert set_password(new_password='first-secret') == 200
    assert set_password(new_password='second-secret') == 400
    assert set_password(new_password='second-secret', current_password='first-secret') == 200


# --- Jobs -----------------------------------------------------------------------------

def test_every_job_opens_real_pages_and_no_other():
    assert set(PAGE_PERMISSIONS) == {'registrations'} | {p for job in JOB_PERMISSIONS.values() for p in job}


def test_access_ends_the_day_after_the_camp_unless_a_manager_extends_it(client, world, team):
    person = world.worker(job='rooms')
    path = f'/camps/{world.camp.id}/rooms'
    world.camp.start_date, world.camp.end_date = date.today() - timedelta(days=3), date.today()
    db.session.commit()
    assert client.get(path, headers=signed_in_as(person)).status_code == 200
    world.camp.end_date = date.today() - timedelta(days=1)
    db.session.commit()
    ended = client.get(path, headers=signed_in_as(person))
    assert ended.status_code == 403 and 'ended' in ended.get_json()['data']['message']
    assert client.get('/auth/me', headers=signed_in_as(person)).get_json()['data']['camps'] == []
    team('PUT', f'/{person.id}/camps/{world.camp.id}', job='rooms', access_ends=date.today().isoformat())
    assert client.get(path, headers=signed_in_as(person)).status_code == 200


def test_changing_and_ending_a_job(client, world, team):
    person = world.worker(job='rooms')
    path = f'/{person.id}/camps/{world.camp.id}'
    assert team('PUT', path, job='shop')[1]['jobs'][0]['permissions'] == ['inventory', 'purchases']
    assert team('PUT', path, job='custom', permissions=['registrations'])[1]['jobs'][0]['permissions'] == ['registrations']
    assert team('PUT', path, job='custom')[0] == 422
    assert team('DELETE', path)[1]['jobs'] == []
    assert camp_grant(person, world.camp) is None


def test_the_gate_checks_people_in_but_cannot_edit_or_cancel(client, world):
    headers = world.staff(job='gate')
    base = f'/camps/registrations/{world.camper.id}'
    assert client.patch(f'{base}/checkin', headers=headers, json={'data': {'has_checked_in': True}}).status_code == 200
    assert client.put(base, headers=headers, json={'data': {'surname': 'X'}}).status_code == 403
    assert client.post(f'{base}/cancel', headers=headers, json={'data': {}}).status_code == 403


# --- Managers -------------------------------------------------------------------------

def test_a_manager_runs_every_camp_in_the_organisation_and_none_outside(client, world, other_world, team):
    second = client.post('/camps', headers=world.as_owner, json={'data': new_camp()}).get_json()['data']
    status, person = team('POST', full_name='Efua', contact='efua@example.com', job='manager')
    assert status == 201 and person['is_manager']
    efua = signed_in_as(User.query.filter_by(email='efua@example.com').one())
    assert {camp['id'] for camp in client.get('/camps', headers=efua).get_json()['data']} == {world.camp.id, second['id']}
    assert client.get(f'/camps/{other_world.camp.id}', headers=efua).status_code == 403


def test_the_last_manager_cannot_be_removed_or_demoted(world, team):
    assert team('PATCH', f'/{world.owner.id}', is_manager=False)[0] == 409
    assert team('DELETE', f'/{world.owner.id}')[0] == 409
    helper = world.worker(job='gate')
    assert team('PATCH', f'/{helper.id}', is_manager=True)[0] == 200
    assert team('PATCH', f'/{world.owner.id}', is_manager=False)[0] == 200


def test_only_managers_of_this_organisation_reach_its_team(client, world, other_world, team):
    assert team('GET', headers=world.staff(job='finance'))[0] == 403
    assert team('GET', headers=other_world.as_owner)[0] == 404
    assert team('DELETE', f'/{other_world.owner.id}')[0] == 404
    camp_elsewhere = {'full_name': 'Ab', 'contact': '0249999999', 'job': 'gate', 'camp_id': other_world.camp.id}
    assert team('POST', **camp_elsewhere)[0] == 400
    assert User.query.filter_by(phone='0249999999').first() is None


def test_removing_someone_ends_everything_but_keeps_their_account(client, world, team):
    person = world.worker(job='gate')
    assert team('DELETE', f'/{person.id}')[0] == 200
    assert client.get(f'/camps/{world.camp.id}', headers=signed_in_as(person)).status_code == 403
    assert db.session.get(User, person.id) and CampWorker.query.filter_by(user_id=person.id).count() == 0


def test_resetting_a_sign_in_ends_old_sessions_and_moves_the_codes(client, world, team, outbox, monkeypatch):
    person = world.worker(job='gate')
    old = signed_in_as(person)
    assert client.get('/auth/me', headers=old).status_code == 200
    from app._shared.one_time_code import utc_now
    monkeypatch.setattr('app.organisation.team.utc_now', lambda: utc_now() + timedelta(seconds=2))
    assert team('POST', f'/{person.id}/reset-sign-in', contact='0241231234')[1]['phone'] == '0241231234'
    assert client.get('/auth/me', headers=old).status_code == 401


def test_a_manager_cannot_reset_someone_who_is_also_in_another_organisation(client, world, other_world, team):
    team('POST', full_name='Shared', contact=other_world.owner.email, job='gate', camp_id=world.camp.id)
    status, answer = team('POST', f'/{other_world.owner.id}/reset-sign-in', contact='0241231234')
    assert status == 409
    assert db.session.get(User, other_world.owner.id).phone is None


def test_people_changes_are_in_the_history(client, world, team):
    team('POST', full_name='Kojo', contact='0245550000', job='gate', camp_id=world.camp.id)
    path = f'/organisations/{world.organisation.id}/history'
    (note,) = client.get(path, headers=world.as_owner).get_json()['data']
    assert (note['action'], note['after']['job'], note['by']) == ('team.add', 'gate', world.owner.full_name)


# --- Settings -------------------------------------------------------------------------

@pytest.fixture
def settings(client, world):
    def call(method, path='', **data):
        response = client.open(f'/organisations/{world.organisation.id}{path}', method=method,
                               headers=world.as_owner, json={'data': data} if data else None)
        return response.status_code, response.get_json()['data']
    return call


def test_settings_are_saved_and_used_for_texts(client, world, settings, outbox):
    status, saved = settings('PUT', name='Grace', colour='#0F6E6E', sms_sender='GRACECH')
    assert status == 200 and saved['colour'] == '#0F6E6E'
    client.post('/register/otp/request', json={'data': {'camper_code': world.camper.camper_code}})
    assert [args[0].sender_id for name, args in outbox if name == 'send_sms_threaded'] == ['GRACECH']


@pytest.mark.parametrize('change', [
    {'colour': '#FFFF00'}, {'colour': 'red'}, {'sms_sender': 'TWELVELETTER'}, {'sms_sender': '12345'}, {'name': ''},
])
def test_unusable_settings_are_refused(settings, change):
    assert settings('PUT', **change)[0] in (400, 422)


def test_contrast_matches_the_known_extremes():
    assert contrast_with_white('#000000') == pytest.approx(21)
    assert contrast_with_white('#FFFFFF') == pytest.approx(1)


def test_a_logo_is_checked_served_and_removed(client, world, settings):
    script = base64.b64encode(b'<svg onload="alert(1)">').decode()
    assert settings('PUT', '/logo', picture=script)[0] == 400
    assert settings('PUT', '/logo', picture='not base64!')[0] == 400
    big = base64.b64encode(b'\x89PNG\r\n\x1a\n' + b'0' * 300 * 1024).decode()
    assert settings('PUT', '/logo', picture=big)[0] == 400
    url = settings('PUT', '/logo', picture=f'data:image/png;base64,{PNG}')[1]['logo_url']
    picture = client.get(url)
    assert (picture.status_code, picture.mimetype) == (200, 'image/png')
    assert settings('DELETE', '/logo')[1]['logo_url'] is None
    assert client.get(url).status_code == 404


# --- Churches -------------------------------------------------------------------------

def test_churches_are_shared_by_every_camp_and_not_repeated(client, world, settings):
    assert settings('POST', '/churches', name='Bethel', district='Kumasi')[0] == 201
    assert settings('POST', '/churches', name=' bethel ', district='KUMASI')[0] == 409
    assert settings('POST', '/churches', name='Bethel', district='Tema')[0] == 201
    rows = [{'name': 'Bethel', 'district': 'Tema'}, {'name': 'Calvary'}, {'name': 'calvary'}]
    assert settings('POST', '/churches/import', churches=rows)[1] == {'added': 1, 'skipped': 2}
    second = client.post('/camps', headers=world.as_owner, json={'data': new_camp()}).get_json()['data']
    names = [c['name'] for c in client.get(f"/camps/{second['id']}/churches", headers=world.as_owner).get_json()['data']]
    assert names == ['Bethel', 'Bethel', 'Calvary', 'home Church']


def test_a_church_with_campers_cannot_be_deleted(world, settings):
    assert settings('GET', '/churches')[1][0]['campers'] == 1
    assert settings('DELETE', f'/churches/{world.church.id}')[0] == 409
    spare = settings('POST', '/churches', name='Spare')[1]
    assert settings('DELETE', f"/churches/{spare['id']}")[0] == 200


def test_another_organisations_church_is_out_of_reach(client, world, other_world, settings):
    assert settings('PUT', f'/churches/{other_world.church.id}', name='Taken')[0] == 404
    path = f'/camps/registrations/{world.camper.id}'
    response = client.put(path, headers=world.as_owner, json={'data': {'church_id': other_world.church.id}})
    assert response.status_code == 400


# --- Camps ----------------------------------------------------------------------------

def new_camp(**extra):
    start = date.today() + timedelta(days=40)
    return {
        'name': 'Next Camp', 'location': 'Accra', 'base_fee': '100', 'capacity': 50,
        'start_date': start.isoformat(), 'end_date': (start + timedelta(days=3)).isoformat(),
        'registration_deadline': f'{start.isoformat()}T00:00:00', **extra,
    }


def test_a_new_camp_can_copy_the_setup_but_never_campers(client, world, other_world):
    world._add(Room(hostel_name='A', room_number='1', room_gender='male', room_capacity=4, is_damaged=True,
                    camp_id=world.camp.id))
    made = client.post('/camps', headers=world.as_owner, json={'data': new_camp(copy_from_camp_id=world.camp.id)})
    camp_id = made.get_json()['data']['id']
    assert [model.query.filter_by(camp_id=camp_id).count()
            for model in (Category, CustomField, Room, Registration)] == [1, 1, 1, 0]
    assert Room.query.filter_by(camp_id=camp_id).one().is_damaged is False
    stolen = new_camp(copy_from_camp_id=other_world.camp.id)
    assert client.post('/camps', headers=world.as_owner, json={'data': stolen}).status_code == 400
    assert Camp.query.filter_by(organisation_id=world.organisation.id).count() == 2


def test_volunteers_cannot_create_camps(client, world, other_world):
    assert client.post('/camps', headers=world.staff('registrations'), json={'data': new_camp()}).status_code == 403
    elsewhere = new_camp(organisation_id=other_world.organisation.id)
    assert client.post('/camps', headers=world.as_owner, json={'data': elsewhere}).status_code == 400


def test_a_camp_with_campers_cannot_be_deleted_but_an_unused_one_can(client, world):
    refused = client.delete(f'/camps/{world.camp.id}', headers=world.as_owner)
    assert refused.status_code == 409 and 'Close it instead' in refused.get_json()['data']['message']
    made = client.post('/camps', headers=world.as_owner, json={'data': new_camp(copy_from_camp_id=world.camp.id)})
    camp_id = made.get_json()['data']['id']
    assert client.delete(f'/camps/{camp_id}', headers=world.as_owner).status_code == 200
    assert db.session.get(Camp, camp_id) is None
    assert Church.query.count() == 1
