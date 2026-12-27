"""Campers, the check-in desk, groups and the waitlist, for camp staff."""

from flask import g

from app._shared.blueprint import Blueprint
from app._shared.paging import Page
from app._shared.schemas import in_data

from . import arrivals, people, sign_up, sign_up_messages
from .models import Camp, Registration
from .people_schemas import (
    CamperQuery,
    CancelSchema,
    CheckInManySchema,
    CheckInSchema,
    DeskQuery,
    GroupQuery,
    PersonEditSchema,
    PersonSchema,
)

people_bp = Blueprint('people', __name__, url_prefix='/camps')


@people_bp.get('/<camp_id>/registrations')
@people_bp.input(CamperQuery, location='query')
@people_bp.doc(summary='List campers', description='One page, newest first. Registered campers unless ?status= says otherwise')
def list_campers(camp_id, query_data):
    page = Page.take(query_data)
    return people.find_campers(camp_id, query_data, page)


@people_bp.post('/<camp_id>/registrations')
@people_bp.input(in_data(PersonSchema))
@people_bp.doc(summary='Add a camper at the desk', description='Works after the deadline, while places are left')
def add_camper(camp_id, json_data):
    camper = sign_up.add_at_desk(Camp.query.filter_by(id=camp_id).one(), json_data['data'])
    sign_up_messages.welcome([camper])
    return {'data': people.camper_detail(camper)}, 201


@people_bp.get('/<camp_id>/desk')
@people_bp.input(DeskQuery, location='query')
@people_bp.doc(summary='Find campers at the desk', description='By scanned card, camper code, name or phone. One page: people still to come first, then by family name')
def find_at_desk(camp_id, query_data):
    page = Page.take(query_data)
    return people.find_at_desk(camp_id, query_data, page)


@people_bp.get('/registrations/<registration_id>')
@people_bp.doc(summary='Get a camper')
def get_camper(registration_id):
    return _camper(registration_id)


@people_bp.put('/registrations/<registration_id>')
@people_bp.input(in_data(PersonEditSchema, partial=True))
@people_bp.doc(summary='Edit a camper', description='A new category also changes what they owe')
def edit_camper(registration_id, json_data):
    people.edit_camper(_find(registration_id), json_data['data'])
    return _camper(registration_id)


@people_bp.patch('/registrations/<registration_id>/checkin')
@people_bp.input(in_data(CheckInSchema))
@people_bp.doc(summary='Check a camper in or out')
def check_in(registration_id, json_data):
    arrivals.check_in(_find(registration_id), json_data['data']['has_checked_in'], g.current_user)
    return _camper(registration_id)


@people_bp.post('/<camp_id>/registrations/check-in')
@people_bp.input(in_data(CheckInManySchema))
@people_bp.doc(summary='Check many campers in or out', description='"changed" is who it marked, "skipped" is who was left out and why')
def check_in_many(camp_id, json_data):
    data = json_data['data']
    return {'data': arrivals.check_in_many(camp_id, data['registration_ids'], data['has_checked_in'], g.current_user)}


@people_bp.get('/<camp_id>/churches/progress')
@people_bp.doc(summary='How far along each church is', description='Registered, arrived, without a room and still owing')
def church_progress(camp_id):
    return {'data': arrivals.church_progress(camp_id)}


@people_bp.post('/registrations/<registration_id>/approve')
@people_bp.doc(summary='Approve a pending registration')
def approve(registration_id):
    people.approve(_find(registration_id))
    return _camper(registration_id)


@people_bp.post('/registrations/<registration_id>/cancel')
@people_bp.input(in_data(CancelSchema))
@people_bp.doc(summary='Cancel a registration', description='Frees the place and bed. The record and payments stay')
def cancel(registration_id, json_data):
    people.cancel(_find(registration_id), json_data['data'].get('reason'))
    return _camper(registration_id)


@people_bp.post('/registrations/<registration_id>/restore')
@people_bp.doc(summary='Bring back a cancelled registration')
def restore(registration_id):
    people.restore(_find(registration_id))
    return _camper(registration_id)


@people_bp.get('/<camp_id>/groups')
@people_bp.input(GroupQuery, location='query')
@people_bp.doc(summary='List groups that signed up together', description='Found by group, payer or member')
def list_groups(camp_id, query_data):
    page = Page.take(query_data)
    return people.list_groups(camp_id, query_data, page)


@people_bp.get('/<camp_id>/waitlist')
@people_bp.doc(summary='List people waiting for a place')
def list_waitlist(camp_id):
    return {'data': people.list_waitlist(camp_id)}


@people_bp.post('/<camp_id>/waitlist/<entry_id>/offer')
@people_bp.doc(summary='Offer a place', description='Holds one place for 48 hours and texts a link')
def offer_place(camp_id, entry_id):
    return {'data': people.offer_place(camp_id, entry_id)}


@people_bp.delete('/<camp_id>/waitlist/<entry_id>')
@people_bp.doc(summary='Remove someone from the waitlist')
def remove_from_waitlist(camp_id, entry_id):
    people.remove_from_waitlist(camp_id, entry_id)
    return {'data': {'message': 'Removed from the waitlist'}}


def _find(registration_id: str) -> Registration:
    return Registration.query.filter_by(id=registration_id).one()


def _camper(registration_id: str):
    return {'data': people.camper_detail(_find(registration_id))}
