"""What a camper can do about their own registration, after proving who they are."""

from app._shared.blueprint import Blueprint
from flask import render_template

from app._shared.api_errors import NotFoundError, ValidationError
from app.extensions import limiter
from app.integrations.mailer import mailer
from app.integrations.qr_service import qr_service
from app.integrations.sms import sms
from app.integrations.threading_utils import (
    send_email_threaded,
    send_sms_threaded,
    threaded_service,
)

from .camper_schemas import CamperUpdateRequestSchema, CodeRequestSchema, CodeVerifySchema
from .camper_session import (
    CODE_LIFETIME,
    SESSION_LENGTH,
    camper_token,
    camper_view,
    check_code,
    start_code,
)
from .models import Registration
from .schemas import RegistrationFormResponseWrapperSchema
from .services import RegistrationService

camper_bp = Blueprint('camper', __name__, url_prefix='/register')
registration_service = RegistrationService()

CODE_LIMIT = '10 per minute'
CODE_MINUTES = int(CODE_LIFETIME.total_seconds() // 60)
CODE_SENT_MESSAGE = (
    'If that camper code is right, we have sent a code to the phone and email on the registration.'
)


@camper_bp.post('/otp/request')
@limiter.limit(CODE_LIMIT)
@camper_bp.input(CodeRequestSchema)
@camper_bp.doc(summary='Send a one-time code', description='Answers the same whether or not the camper code exists')
def request_otp(json_data):
    data = json_data['data']
    started = start_code(data['camper_code'], data.get('camp_id'))
    if started:
        _send_code(*started)
    return {'data': {'message': CODE_SENT_MESSAGE}}


@camper_bp.post('/otp/verify')
@limiter.limit(CODE_LIMIT)
@camper_bp.input(CodeVerifySchema)
@camper_bp.doc(summary='Check a one-time code', description='Returns the registration and a token that opens only it')
def verify_otp(json_data):
    data = json_data['data']
    try:
        registration = check_code(data['camper_code'], data['otp_code'], data.get('camp_id'))
    except ValueError as error:
        raise ValidationError(str(error)) from error
    return {'data': {
        **camper_view(registration),
        'access_token': camper_token(registration),
        'expires_in': int(SESSION_LENGTH.total_seconds()),
    }}


@camper_bp.get('/registration/<registration_id>')
@camper_bp.doc(summary='Get my registration')
def get_registration(registration_id):
    return {'data': camper_view(_own(registration_id))}


@camper_bp.put('/registration/<registration_id>')
@camper_bp.input(CamperUpdateRequestSchema)
@camper_bp.doc(summary='Update my details', description='Price, payment, arrival and room cannot be changed here')
def update_registration(registration_id, json_data):
    try:
        registration_service.update_registration(registration_id, json_data['data'])
    except ValueError as error:
        raise ValidationError(str(error)) from error
    return {'data': camper_view(_own(registration_id))}


@camper_bp.get('/registration/<registration_id>/form')
@camper_bp.output(RegistrationFormResponseWrapperSchema)
@camper_bp.doc(summary='Get the questions, churches and categories for my camp')
def get_form(registration_id):
    form = registration_service.get_registration_form(_own(registration_id).camp_id)
    if form is None:
        raise NotFoundError('This camp is closed, so details can no longer be changed here')
    return {'data': form}


@camper_bp.get('/registration/<registration_id>/qr-code')
@camper_bp.doc(summary='Get my QR code')
def get_qr_code(registration_id):
    registration = _own(registration_id)
    image = qr_service.generate_camper_qr_code(registration.id, registration.camper_code, 'base64')
    return {'data': {'qr_code_base64': image, 'camper_code': registration.camper_code}}


def _own(registration_id: str) -> Registration:
    registration = registration_service.get_registration_by_id(registration_id)
    if registration is None:
        raise NotFoundError('Registration not found')
    return registration


def _send_code(registration: Registration, code: str) -> None:
    camp = registration.camp
    if registration.phone_number:
        text = (
            f'Your code for {camp.name} is {code}. It works once, for {CODE_MINUTES} minutes. '
            'Do not share it.'
        )
        threaded_service.execute_in_thread(send_sms_threaded, sms, registration.phone_number, text)
    if registration.email:
        otp_data = {
            'otp_code': code,
            'camper_name': f'{registration.surname} {registration.last_name}',
        }
        body = render_template('otp-verification.html', otp_data=otp_data, camp=camp)
        threaded_service.execute_in_thread(
            send_email_threaded, mailer, [registration.email],
            f'Your code for {camp.name}', body, None, True,
        )
