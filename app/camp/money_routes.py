"""Payment and ledger routes. Access is checked in ``app/_shared/access.py``."""

from app._shared.blueprint import Blueprint
from flask import request

from .._shared.auth import get_current_user
from . import money
from .audit import camp_history
from .money_schemas import ReasonRequestSchema
from .schemas import (
    FinancialListResponseWrapperSchema,
    FinancialRequestWrapperSchema,
    FinancialResponseWrapperSchema,
    PaymentCreateRequestSchema,
)

money_bp = Blueprint('money', __name__, url_prefix='/camps')


@money_bp.get('/<camp_id>/payments')
@money_bp.doc(summary='List payments', description='Every payment in a camp, void ones included')
def list_payments(camp_id):
    return {'data': money.camp_payments(camp_id)}


@money_bp.post('/<camp_id>/payments')
@money_bp.input(PaymentCreateRequestSchema)
@money_bp.doc(summary='Record a payment', description='Shared out by what each camper owes')
def record_payment(camp_id, json_data):
    return {'data': money.record_payment(camp_id, json_data['data'], get_current_user())}, 201


@money_bp.post('/payments/<payment_id>/void')
@money_bp.input(ReasonRequestSchema)
@money_bp.doc(summary='Void a payment', description='Voids the whole receipt the payment is part of')
def void_payment(payment_id, json_data):
    reason = json_data['data']['reason']
    return {'data': money.void_receipt(payment_id, reason, get_current_user())}


@money_bp.get('/<camp_id>/financials')
@money_bp.output(FinancialListResponseWrapperSchema)
@money_bp.doc(summary='List ledger entries', description='Add ?deleted=true for deleted entries only')
def list_entries(camp_id):
    return {'data': money.ledger(camp_id, deleted=request.args.get('deleted') == 'true')}


@money_bp.get('/<camp_id>/financials/counted-twice')
@money_bp.doc(summary='List overpayments recorded twice', description='Read only; nothing is changed')
def list_counted_twice(camp_id):
    return {'data': money.counted_twice(camp_id)}


@money_bp.post('/<camp_id>/financials')
@money_bp.input(FinancialRequestWrapperSchema)
@money_bp.output(FinancialResponseWrapperSchema, status_code=201)
@money_bp.doc(summary='Add a ledger entry')
def add_entry(camp_id, json_data):
    data = {**json_data['data'], 'recorded_by': get_current_user().id}
    return _entry_view(money.add_entry(camp_id, data)), 201


@money_bp.get('/financials/<financial_id>')
@money_bp.output(FinancialResponseWrapperSchema)
@money_bp.doc(summary='Get a ledger entry')
def get_entry(financial_id):
    return _entry_view(money.get_entry(financial_id))


@money_bp.put('/financials/<financial_id>')
@money_bp.input(FinancialRequestWrapperSchema(partial=True))
@money_bp.output(FinancialResponseWrapperSchema)
@money_bp.doc(summary='Correct a ledger entry', description='The old values stay in the history')
def edit_entry(financial_id, json_data):
    return _entry_view(money.edit_entry(financial_id, json_data['data']))


@money_bp.delete('/financials/<financial_id>')
@money_bp.output(FinancialResponseWrapperSchema)
@money_bp.doc(summary='Delete a ledger entry', description='Needs ?reason=. Can be restored')
def delete_entry(financial_id):
    entry = money.delete_entry(financial_id, request.args.get('reason'), get_current_user())
    return _entry_view(entry)


@money_bp.post('/financials/<financial_id>/restore')
@money_bp.output(FinancialResponseWrapperSchema)
@money_bp.doc(summary='Restore a deleted ledger entry')
def restore_entry(financial_id):
    return _entry_view(money.restore_entry(financial_id))


@money_bp.get('/<camp_id>/history')
@money_bp.doc(summary='Recent changes to money, access and arrivals')
def get_history(camp_id):
    return {'data': camp_history(camp_id)}


def _entry_view(entry):
    return {'data': money.ledger_view([entry])[0]}
