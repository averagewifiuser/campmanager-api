"""The overview, meals being served, rooms in bulk, and the program."""

from flask import g

from app._shared.api_errors import ValidationError
from app._shared.blueprint import Blueprint
from app._shared.paging import Page, PageQuery
from app._shared.schemas import in_data

from . import meals, program, room_fill
from .day_schemas import FillRoomsSchema, RoomBatchSchema, ServeSchema, SessionSchema, SuggestRoomsSchema
from .models import Camp
from .overview import camp_overview
from .room_batch import add_rooms
from .services import RoomAllocationService

MONEY_PAGES = {'payments', 'financials'}

day_bp = Blueprint('day', __name__, url_prefix='/camps')


@day_bp.get('/<camp_id>/overview')
@day_bp.doc(summary='Get the numbers for a camp', description='"money" is null for people whose job excludes it')
def get_overview(camp_id):
    shows_money = bool(MONEY_PAGES & g.current_grant.permissions)
    return {'data': camp_overview(Camp.query.filter_by(id=camp_id).one(), shows_money)}


@day_bp.get('/<camp_id>/meals')
@day_bp.doc(summary='List meals with plates served and left')
def list_meals(camp_id):
    return {'data': meals.meal_list(camp_id)}


@day_bp.post('/<camp_id>/meals/serve')
@day_bp.input(in_data(ServeSchema))
@day_bp.doc(summary='Serve a plate', description='"result" is served, already_served, none_left, not_registered or unknown')
def serve_meal(camp_id, json_data):
    return {'data': meals.serve(camp_id, **json_data['data'], user=g.current_user)}


@day_bp.get('/<camp_id>/meals/<food_id>/served')
@day_bp.input(PageQuery, location='query')
@day_bp.doc(summary='List who has had a meal', description='One page, latest first')
def list_served(camp_id, food_id, query_data):
    return meals.served_to(camp_id, food_id, Page.take(query_data))


@day_bp.post('/<camp_id>/rooms/batch')
@day_bp.input(in_data(RoomBatchSchema))
@day_bp.doc(summary='Add many rooms', description='Rooms the camp already has are skipped. "preview" saves nothing')
def add_room_batch(camp_id, json_data):
    data = json_data['data']
    return {'data': add_rooms(camp_id, data['rooms'], data['preview'])}


@day_bp.post('/<camp_id>/room-allocations/suggest')
@day_bp.input(in_data(SuggestRoomsSchema))
@day_bp.doc(summary='Suggest rooms for many campers', description='Saves nothing. Churches stay together, then ages')
def suggest_rooms(camp_id, json_data):
    data = json_data['data']
    return {'data': room_fill.suggest(camp_id, data['registration_ids'], data.get('hostel_name'))}


@day_bp.post('/<camp_id>/room-allocations/batch')
@day_bp.input(in_data(FillRoomsSchema))
@day_bp.doc(summary='Put campers in many rooms', description='All of them, or none if any room no longer fits')
def fill_rooms(camp_id, json_data):
    try:
        allocations = RoomAllocationService().fill_rooms(camp_id, json_data['data']['rooms'], g.current_user.id)
    except ValueError as error:
        raise ValidationError(str(error)) from error
    return {'data': {'placed': len(allocations)}}, 201


@day_bp.get('/<camp_id>/program')
@day_bp.doc(summary='List program sessions')
def list_sessions(camp_id):
    return {'data': program.list_sessions(camp_id)}


@day_bp.post('/<camp_id>/program')
@day_bp.input(in_data(SessionSchema))
@day_bp.doc(summary='Add a program session')
def add_session(camp_id, json_data):
    return {'data': program.add_session(camp_id, json_data['data'])}, 201


@day_bp.put('/<camp_id>/program/<session_id>')
@day_bp.input(in_data(SessionSchema, partial=True))
@day_bp.doc(summary='Edit a program session')
def edit_session(camp_id, session_id, json_data):
    return {'data': program.edit_session(camp_id, session_id, json_data['data'])}


@day_bp.delete('/<camp_id>/program/<session_id>')
@day_bp.doc(summary='Delete a program session')
def delete_session(camp_id, session_id):
    program.delete_session(camp_id, session_id)
    return {'data': {'message': 'Session deleted'}}
