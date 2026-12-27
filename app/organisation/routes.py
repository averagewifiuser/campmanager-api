"""An organisation's settings, team and churches."""

from flask import g, make_response

from app._shared.api_errors import NotFoundError
from app._shared.schemas import in_data
from app._shared.blueprint import Blueprint
from app.camp.audit import organisation_history

from . import churches, settings, team
from .models import Organisation
from .schemas import (
    ChurchListSchema,
    ChurchSchema,
    ContactSchema,
    JobSchema,
    LogoSchema,
    ManagerSchema,
    NewPersonSchema,
    SettingsSchema,
)

LOGO_CACHE_SECONDS = 24 * 60 * 60

organisation_bp = Blueprint('organisation', __name__, url_prefix='/organisations/<organisation_id>')


@organisation_bp.get('')
@organisation_bp.doc(summary='Get an organisation')
def get_organisation(organisation_id):
    return {'data': g.organisation.to_dict()}


@organisation_bp.put('')
@organisation_bp.input(in_data(SettingsSchema))
@organisation_bp.doc(summary='Change the name, colour or message settings')
def edit_organisation(organisation_id, json_data):
    return {'data': settings.edit_settings(g.organisation, json_data['data']).to_dict()}


@organisation_bp.get('/logo')
@organisation_bp.doc(summary='The logo picture', description='Public, because registration pages show it')
def get_logo(organisation_id):
    organisation = Organisation.query.filter_by(id=organisation_id).first()
    if organisation is None or not organisation.logo_type:
        raise NotFoundError('No logo')
    response = make_response(organisation.logo)
    response.headers['Content-Type'] = organisation.logo_type
    response.headers['Cache-Control'] = f'public, max-age={LOGO_CACHE_SECONDS}'
    return response


@organisation_bp.put('/logo')
@organisation_bp.input(in_data(LogoSchema))
@organisation_bp.doc(summary='Set the logo')
def set_logo(organisation_id, json_data):
    return {'data': settings.set_logo(g.organisation, json_data['data']['picture']).to_dict()}


@organisation_bp.delete('/logo')
@organisation_bp.doc(summary='Remove the logo')
def remove_logo(organisation_id):
    return {'data': settings.remove_logo(g.organisation).to_dict()}


@organisation_bp.get('/history')
@organisation_bp.doc(summary='Recent changes to settings and people')
def get_history(organisation_id):
    return {'data': organisation_history(organisation_id)}


@organisation_bp.get('/team')
@organisation_bp.doc(summary='Everyone in the organisation and their jobs')
def list_team(organisation_id):
    return {'data': team.list_team(g.organisation)}


@organisation_bp.post('/team')
@organisation_bp.input(in_data(NewPersonSchema))
@organisation_bp.doc(summary='Add someone by phone or email')
def add_person(organisation_id, json_data):
    return {'data': team.add_person(g.organisation, json_data['data'])}, 201


@organisation_bp.patch('/team/<user_id>')
@organisation_bp.input(in_data(ManagerSchema))
@organisation_bp.doc(summary='Make someone a manager, or stop them being one')
def set_manager(organisation_id, user_id, json_data):
    return {'data': team.set_manager(g.organisation, user_id, json_data['data']['is_manager'])}


@organisation_bp.delete('/team/<user_id>')
@organisation_bp.doc(summary='Remove someone from the organisation')
def remove_person(organisation_id, user_id):
    team.remove_person(g.organisation, user_id)
    return {'data': {'message': 'Removed from the team'}}


@organisation_bp.post('/team/<user_id>/reset-sign-in')
@organisation_bp.input(in_data(ContactSchema))
@organisation_bp.doc(summary='Sign someone out everywhere and change where their codes go')
def reset_sign_in(organisation_id, user_id, json_data):
    return {'data': team.reset_sign_in(g.organisation, user_id, json_data['data']['contact'])}


@organisation_bp.put('/team/<user_id>/camps/<camp_id>')
@organisation_bp.input(in_data(JobSchema))
@organisation_bp.doc(summary="Set someone's job in a camp")
def set_job(organisation_id, user_id, camp_id, json_data):
    return {'data': team.set_job(g.organisation, user_id, camp_id, json_data['data'])}


@organisation_bp.delete('/team/<user_id>/camps/<camp_id>')
@organisation_bp.doc(summary="End someone's job in a camp")
def end_job(organisation_id, user_id, camp_id):
    return {'data': team.end_job(g.organisation, user_id, camp_id)}


@organisation_bp.get('/churches')
@organisation_bp.doc(summary='List churches')
def list_churches(organisation_id):
    counts = churches.camper_counts(organisation_id)
    return {'data': [
        {**church.to_dict(), 'campers': counts.get(church.id, 0)}
        for church in churches.list_churches(organisation_id)
    ]}


@organisation_bp.post('/churches')
@organisation_bp.input(in_data(ChurchSchema))
@organisation_bp.doc(summary='Add a church')
def add_church(organisation_id, json_data):
    return {'data': churches.add_church(organisation_id, json_data['data']).to_dict()}, 201


@organisation_bp.post('/churches/import')
@organisation_bp.input(in_data(ChurchListSchema))
@organisation_bp.doc(summary='Add many churches, skipping ones already listed')
def import_churches(organisation_id, json_data):
    return {'data': churches.add_churches(organisation_id, json_data['data']['churches'])}, 201


@organisation_bp.put('/churches/<church_id>')
@organisation_bp.input(in_data(ChurchSchema))
@organisation_bp.doc(summary='Edit a church')
def edit_church(organisation_id, church_id, json_data):
    return {'data': churches.edit_church(organisation_id, church_id, json_data['data']).to_dict()}


@organisation_bp.delete('/churches/<church_id>')
@organisation_bp.doc(summary='Delete a church no camper has used')
def delete_church(organisation_id, church_id):
    churches.delete_church(organisation_id, church_id)
    return {'data': {'message': 'Church deleted'}}
