"""Payments and the ledger: money is counted once and nothing disappears without a reason."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.camp.audit import AuditEntry
from app.camp.models import Financial, Payment, Pledge
from app.camp.money import COUNTED_TWICE_PREFIX, new_reference, share_out, staff_names
from app.extensions import db
from app.user.models import User
from release_check import report


def pay(client, world, amount, campers=None, **extra):
    campers = campers or [world.camper]
    body = {'amount': amount, 'payment_channel': 'cash', 'registration_ids': [c.id for c in campers], **extra}
    return client.post(f'/camps/{world.camp.id}/payments', headers=world.as_owner, json={'data': body})


def ledger(client, world, query=''):
    return client.get(f'/camps/{world.camp.id}/financials{query}', headers=world.as_owner).get_json()['data']


def entry(world, **values):
    base = {'amount': 50, 'received_by': 'Yaw', 'transaction_type': 'income', 'description': 'Offering',
            'transaction_category': 'offering', 'payment_method': 'cash', 'camp_id': world.camp.id,
            'recorded_by': world.owner.id, 'reference_number': new_reference()}
    return world._add(Financial(**{**base, **values}))


def takings(client, world):
    return Decimal(str(client.get(f'/camps/{world.camp.id}/overview', headers=world.as_owner)
                       .get_json()['data']['money']['received']))


# --- Sharing out ----------------------------------------------------------------------

@pytest.mark.parametrize('amount, balances, shares, extra', [
    ('90', {'a': '100', 'b': '100', 'c': '100'}, ['30', '30', '30'], '0'),
    ('100', {'a': '100', 'b': '100', 'c': '100'}, ['33.34', '33.33', '33.33'], '0'),
    ('60', {'a': '100', 'b': '20'}, ['50', '10'], '0'),
    ('0.01', {'a': '100', 'b': '100'}, ['0.01', '0'], '0'),
    ('150', {'a': '100', 'b': '20'}, ['100', '20'], '30'),
    ('50', {'a': '0', 'b': '-10'}, ['0', '0'], '50'),
    ('50', {'a': '0', 'b': '80'}, ['0', '50'], '0'),
])
def test_share_out(amount, balances, shares, extra):
    owed = {key: Decimal(value) for key, value in balances.items()}
    result, left_over = share_out(Decimal(amount), owed)
    assert list(result.values()) == [Decimal(share) for share in shares]
    assert left_over == Decimal(extra)
    assert sum(result.values()) + left_over == Decimal(amount)


# --- Recording ------------------------------------------------------------------------

def test_an_overpayment_is_one_income_row_for_what_was_received(client, world):
    response = pay(client, world, 130)
    assert response.status_code == 201
    (income,) = ledger(client, world)
    assert Decimal(income['amount']) == 130
    assert '30.00 more than was owed' in income['description']
    paid = response.get_json()['data']
    assert [(p['amount'], len(p['registrations'])) for p in paid] == [(100, 1), (30, 0)]
    assert takings(client, world) == 130


def test_a_group_with_different_balances_uses_all_the_money(client, world):
    cheap = world.add_camper(owes='20.00')
    pay(client, world, 110, [world.camper, cheap])
    assert cheap.get_outstanding_balance() + world.camper.get_outstanding_balance() == 10
    assert sum(p.amount for p in Payment.query.all()) == 110


def test_paying_in_full_marks_the_camper_paid_and_tells_them(client, world, outbox):
    pay(client, world, 40)
    assert not world.camper.has_paid
    pay(client, world, 60)
    assert world.camper.has_paid
    texts = [args[2] for name, args in outbox if name == 'send_sms_threaded']
    assert 'You still owe GHS 60.00' in texts[0]
    assert 'fully paid' in texts[1]


def test_no_money_is_recorded_for_a_camper_from_another_camp(client, world, other_world):
    response = pay(client, world, 10, [world.camper, other_world.camper])
    assert response.status_code == 400
    assert Payment.query.count() == Financial.query.count() == 0


@pytest.mark.parametrize('amount', [0, -5, 'abc', '1.005', 'NaN'])
def test_bad_amounts_are_refused_with_a_reason(client, world, amount):
    response = pay(client, world, amount)
    assert response.status_code in (400, 422)
    assert response.get_json()['data']['message']
    assert Payment.query.count() == 0


def test_the_payment_list_names_who_took_the_money(client, world):
    pay(client, world, 10)
    rows = client.get(f'/camps/{world.camp.id}/payments', headers=world.as_owner).get_json()['data']
    assert [row['recorded_by'] for row in rows] == [world.owner.full_name]


# --- Voiding --------------------------------------------------------------------------

def void(client, world, payment_id, reason='Typed twice'):
    return client.post(f'/camps/payments/{payment_id}/void', headers=world.as_owner,
                       json={'data': {'reason': reason}})


def test_voiding_undoes_the_whole_receipt_and_keeps_the_rows(client, world):
    friend = world.add_camper()
    first = pay(client, world, 250, [world.camper, friend]).get_json()['data'][0]
    assert void(client, world, first['id']).status_code == 200
    db.session.expire_all()
    assert not world.camper.has_paid and not friend.has_paid
    assert friend.get_outstanding_balance() == 100
    assert takings(client, world) == 0
    assert ledger(client, world) == []
    assert Payment.query.count() == 3
    assert {p.void_reason for p in Payment.query.all()} == {'Typed twice'}


def test_voiding_twice_or_without_a_reason_is_refused(client, world):
    first = pay(client, world, 10).get_json()['data'][0]
    assert void(client, world, first['id'], '   ').status_code == 400
    assert void(client, world, first['id']).status_code == 200
    assert void(client, world, first['id']).status_code == 409


def test_voiding_an_old_overpayment_removes_both_of_its_rows(client, world):
    first = pay(client, world, 100).get_json()['data'][0]
    entry(world, amount=20, description=COUNTED_TWICE_PREFIX + first['payment_reference'],
          transaction_category='camp_payment')
    void(client, world, first['id'])
    assert ledger(client, world) == []


# --- The ledger -----------------------------------------------------------------------

def test_adding_an_entry(client, world):
    body = {'amount': '12.50', 'received_by': 'Yaw', 'transaction_type': 'expense', 'description': 'Ice',
            'transaction_category': 'camp_expense', 'date': '2026-01-02T00:00:00', 'payment_method': 'momo'}
    response = client.post(f'/camps/{world.camp.id}/financials', headers=world.as_owner, json={'data': body})
    assert response.status_code == 201
    (row,) = ledger(client, world)
    assert (row['amount'], row['recorded_by']) == ('12.5', world.owner.full_name)


def test_an_entry_typed_in_today_is_above_a_payment_taken_earlier_today(client, world):
    pay(client, world, 100)
    entry(world, description='Yesterday', date=datetime.now(timezone.utc) - timedelta(days=1))
    entry(world, description='Taxi', date=datetime.combine(datetime.now(timezone.utc).date(), datetime.min.time()))
    assert [row['description'] for row in ledger(client, world)] == ['Taxi', 'Payment for camp registration', 'Yesterday']


def test_editing_keeps_who_recorded_it_and_what_it_said_before(client, world):
    row = entry(world)
    response = client.put(f'/camps/financials/{row.id}', headers=world.as_owner,
                          json={'data': {'amount': 45, 'reason': 'Counted again'}})
    assert response.status_code == 200
    db.session.expire_all()
    assert row.amount == 45
    assert row.recorded_by == world.owner.id, 'a name was written over the ID'
    note = AuditEntry.query.filter_by(action='ledger.edit').one()
    assert (note.before, note.after, note.reason) == ({'amount': '50.00'}, {'amount': '45.00'}, 'Counted again')


def test_a_deleted_entry_needs_a_reason_and_can_come_back(client, world):
    path = f'/camps/financials/{entry(world).id}'
    assert client.delete(path, headers=world.as_owner).status_code == 400
    assert client.delete(f'{path}?reason=Duplicate', headers=world.as_owner).status_code == 200
    assert ledger(client, world) == []
    (gone,) = ledger(client, world, '?deleted=true')
    assert (gone['delete_reason'], gone['deleted_by']) == ('Duplicate', world.owner.full_name)
    assert client.post(f'{path}/restore', headers=world.as_owner).status_code == 200
    assert len(ledger(client, world)) == 1


def test_a_receipts_own_row_is_changed_only_by_voiding(client, world):
    first = pay(client, world, 100).get_json()['data'][0]
    (row,) = ledger(client, world)
    assert row['from_payment'] is True
    path = f"/camps/financials/{row['id']}"
    assert client.delete(f'{path}?reason=x', headers=world.as_owner).status_code == 409
    assert client.put(path, headers=world.as_owner, json={'data': {'amount': 1}}).status_code == 409
    assert client.put(path, headers=world.as_owner, json={'data': {'description': 'Desk 2'}}).status_code == 200
    void(client, world, first['id'])
    assert client.post(f'{path}/restore', headers=world.as_owner).status_code == 409


def test_old_overpayments_are_listed_and_can_be_removed_by_hand(client, world):
    first = pay(client, world, 100).get_json()['data'][0]
    repeat = entry(world, amount=20, description=COUNTED_TWICE_PREFIX + first['payment_reference'])
    path = f'/camps/{world.camp.id}/financials/counted-twice'
    (pair,) = client.get(path, headers=world.as_owner).get_json()['data']
    assert (pair['original']['from_payment'], pair['repeat']['from_payment']) == (True, False)
    assert (pair['repeat']['id'], pair['original']['amount']) == (repeat.id, 100)
    assert len(ledger(client, world)) == 2, 'listing must not change anything'
    assert client.delete(f'/camps/financials/{repeat.id}?reason=twice', headers=world.as_owner).status_code == 200
    assert client.get(path, headers=world.as_owner).get_json()['data'] == []


def test_a_new_overpayment_is_never_listed_as_counted_twice(client, world):
    pay(client, world, 150)
    path = f'/camps/{world.camp.id}/financials/counted-twice'
    assert client.get(path, headers=world.as_owner).get_json()['data'] == []


def test_history_is_for_managers(client, world):
    row = entry(world)
    client.delete(f'/camps/financials/{row.id}?reason=x', headers=world.as_owner)
    path = f'/camps/{world.camp.id}/history'
    (note,) = client.get(path, headers=world.as_owner).get_json()['data']
    assert (note['action'], note['by']) == ('ledger.delete', world.owner.full_name)
    assert client.get(path, headers=world.staff('financials')).status_code == 403


def test_a_cheque_towards_a_pledge_is_accepted_and_recorded_once(client, world):
    pledge = world._add(Pledge(amount=80, camper_id=world.camper.id, camp_id=world.camp.id, status='pending'))
    response = client.post(f'/camps/pledges/{pledge.id}/fulfillments?camp_id={world.camp.id}', headers=world.as_owner,
                           json={'data': {'amount': 30, 'payment_method': 'cheque'}})
    assert response.status_code == 201, response.get_json()
    assert [Decimal(row['amount']) for row in ledger(client, world)] == [30]


def test_a_pledge_payment_says_how_much_has_come_in(client, world):
    pledge = client.post(f'/camps/{world.camp.id}/pledges', headers=world.as_owner, json={'data': {
        'amount': 500, 'camper_id': world.camper.id, 'status': 'pending'}}).get_json()['data']
    client.post(f"/camps/pledges/{pledge['id']}/fulfillments", headers=world.as_owner,
                json={'data': {'amount': 200, 'payment_method': 'momo'}})
    (row,) = ledger(client, world)
    assert (row['description'], row['from_payment']) == ('Pledge payment, 200.00 of 500.00 received so far', False)


def test_staff_names_ignores_blanks_and_strangers(world):
    assert staff_names([None, '', 'Yaw', world.owner.id]) == {world.owner.id: world.owner.full_name}


def test_the_release_check_lists_managers_lost_accounts_and_double_counting(client, world):
    first = pay(client, world, 100).get_json()['data'][0]
    entry(world, amount=20, description=COUNTED_TWICE_PREFIX + first['payment_reference'])
    db.session.add(User(full_name='Lost Person', email='lost@example.com'))
    world.worker(job='gate')
    world.owner.role = 'camp_manager'
    db.session.commit()
    lines = list(report(db.session.connection()))
    accounts = lines.index('Accounts in no camp. They will not be able to open anything')
    assert any('lost@example.com' in line for line in lines[accounts:])
    assert '  home: 1 entries, 20.00' in lines
    assert any(line.startswith('  payments amount: 100') for line in lines)
    assert Financial.query.filter_by(is_deleted=False).count() == 2


def test_listing_payments_uses_a_fixed_number_of_queries(client, world):
    def count_queries():
        seen = []
        listen = lambda *args: seen.append(args[2])  # noqa: E731
        db.event.listen(db.engine, 'before_cursor_execute', listen)
        rows = client.get(f'/camps/{world.camp.id}/payments', headers=world.as_owner).get_json()['data']
        db.event.remove(db.engine, 'before_cursor_execute', listen)
        assert all(row['registrations'][0]['id'] == world.camper.id for row in rows)
        return len(seen)
    pay(client, world, 1)
    few = count_queries()
    for _ in range(8):
        pay(client, world, 1)
    assert count_queries() == few
