"""Signing in and out, and your own account."""

from flask import g
from flask_jwt_extended import jwt_required

from app._shared.access import signed_in_user
from app._shared.api_errors import AuthenticationError, ValidationError
from app._shared.blueprint import Blueprint
from app.extensions import limiter
from app.organisation.access import account_view

from . import services
from .schemas import (
    LoginRequestSchema,
    PasswordChangeRequestSchema,
    ProfileUpdateRequestSchema,
    SignInCodeCheckRequestSchema,
    SignInCodeRequestSchema,
)

SIGN_IN_LIMIT = '20 per minute'
CODE_SENT_MESSAGE = 'If that phone or email is on a team, we have sent it a code.'

user_bp = Blueprint('user', __name__, url_prefix='/auth')


@user_bp.post('/login')
@limiter.limit(SIGN_IN_LIMIT)
@user_bp.input(LoginRequestSchema)
@user_bp.doc(summary='Sign in with an email and password')
def login(json_data):
    user = services.sign_in_with_password(**json_data['data'])
    if user is None:
        raise AuthenticationError('Invalid email or password')
    return {'data': services.start_session(user)}


@user_bp.post('/code/request')
@limiter.limit(SIGN_IN_LIMIT)
@user_bp.input(SignInCodeRequestSchema)
@user_bp.doc(summary='Send a sign-in code', description='Answers the same whether or not the person is on a team')
def request_code(json_data):
    services.send_sign_in_code(json_data['data']['contact'])
    return {'data': {'message': CODE_SENT_MESSAGE}}


@user_bp.post('/code/verify')
@limiter.limit(SIGN_IN_LIMIT)
@user_bp.input(SignInCodeCheckRequestSchema)
@user_bp.doc(summary='Sign in with a code')
def verify_code(json_data):
    try:
        user = services.sign_in_with_code(**json_data['data'])
    except ValueError as error:
        raise ValidationError(str(error)) from error
    return {'data': services.start_session(user)}


@user_bp.post('/refresh')
@user_bp.doc(summary='Get a new access token with a refresh token')
@jwt_required(refresh=True)
def refresh():
    user = signed_in_user()
    return {'data': {
        'access_token': services.access_token_for(user),
        'expires_in': int(services.ACCESS_LIFETIME.total_seconds()),
    }}


@user_bp.post('/logout')
@user_bp.doc(summary='Sign out', description='The app forgets its tokens; nothing is stored here')
def logout():
    return {'data': {'message': 'Signed out'}}


@user_bp.get('/me')
@user_bp.doc(summary='My account, organisations and open camps')
def get_current_user():
    return {'data': account_view(g.current_user)}


@user_bp.put('/me')
@user_bp.input(ProfileUpdateRequestSchema)
@user_bp.doc(summary='Change my name, phone or email')
def update_current_user(json_data):
    return {'data': account_view(services.update_account(g.current_user, json_data['data']))}


@user_bp.put('/me/password')
@user_bp.input(PasswordChangeRequestSchema)
@user_bp.doc(summary='Set or change my password')
def change_password(json_data):
    services.change_password(g.current_user, **json_data['data'])
    return {'data': {'message': 'Password saved'}}
