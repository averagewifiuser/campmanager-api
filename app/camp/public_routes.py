"""Signing up for a camp. Nobody is signed in here."""

from flask import request

from app._shared.blueprint import Blueprint
from app._shared.schemas import in_data
from app.extensions import limiter

from . import program, sign_up, sign_up_messages
from .models import Registration
from .people_schemas import SignUpSchema, WaitlistSchema

# Generous, because a whole church may sign up from one shared connection
SIGN_UP_LIMIT = '60 per minute'

public_bp = Blueprint('public', __name__, url_prefix='/register')


@public_bp.get('/<door_name>')
@public_bp.doc(
    summary='Get the sign-up form',
    description='For a registration link token or a camp ID. "state" says whether it is open, closed or full',
)
def get_form(door_name):
    return {'data': sign_up.sign_up_form(sign_up.open_door(door_name), request.args.get('offer'))}


@public_bp.post('/<door_name>')
@limiter.limit(SIGN_UP_LIMIT)
@public_bp.input(in_data(SignUpSchema))
@public_bp.doc(summary='Sign up', description='One person, or a group with one payer. All get in or none do')
def submit(door_name, json_data):
    campers = sign_up.sign_up(sign_up.open_door(door_name), json_data['data'])
    sign_up_messages.welcome(campers)
    return {'data': {
        'campers': [_receipt(camper) for camper in campers],
        'total_amount': float(sum(camper.total_amount for camper in campers)),
    }}, 201


@public_bp.post('/<door_name>/waitlist')
@limiter.limit(SIGN_UP_LIMIT)
@public_bp.input(in_data(WaitlistSchema))
@public_bp.doc(summary='Join the waitlist of a full camp')
def join_waitlist(door_name, json_data):
    entry = sign_up.join_waitlist(sign_up.open_door(door_name), **json_data['data'])
    return {'data': {'name': entry.name, 'phone': entry.phone}}, 201


@public_bp.get('/<door_name>/program')
@public_bp.doc(summary='Get the camp program')
def get_program(door_name):
    camp = sign_up.open_door(door_name).camp
    return {'data': {
        'camp': {'name': camp.name, 'location': camp.location},
        'organisation': camp.organisation.brand(),
        'sessions': program.list_sessions(camp.id),
    }}


def _receipt(camper: Registration):
    """The code is held back until someone has approved the registration."""
    waiting = camper.status == Registration.PENDING
    return {
        'name': f'{camper.surname} {camper.last_name}',
        'camper_code': None if waiting else camper.camper_code,
        'status': camper.status,
        'total_amount': float(camper.total_amount),
    }
