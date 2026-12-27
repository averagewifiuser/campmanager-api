from apiflask import Schema
from marshmallow import fields, validate

CONTACT = validate.Length(min=5, max=255)


class LoginSchema(Schema):
    email = fields.Email(required=True)
    password = fields.String(required=True)


class LoginRequestSchema(Schema):
    data = fields.Nested(LoginSchema, required=True)


class SignInCodeSchema(Schema):
    contact = fields.String(required=True, validate=CONTACT, metadata={'description': 'Phone or email'})


class SignInCodeRequestSchema(Schema):
    data = fields.Nested(SignInCodeSchema, required=True)


class SignInCodeCheckSchema(SignInCodeSchema):
    code = fields.String(required=True, validate=validate.Length(min=1, max=12))


class SignInCodeCheckRequestSchema(Schema):
    data = fields.Nested(SignInCodeCheckSchema, required=True)


class ProfileUpdateSchema(Schema):
    """What a person may change about themselves. Their access is not on this list."""
    email = fields.Email(allow_none=True)
    phone = fields.String(allow_none=True)
    full_name = fields.String(validate=validate.Length(min=2, max=255))


class ProfileUpdateRequestSchema(Schema):
    data = fields.Nested(ProfileUpdateSchema, required=True)


class PasswordChangeSchema(Schema):
    current_password = fields.String(allow_none=True)
    new_password = fields.String(required=True, validate=validate.Length(min=8))


class PasswordChangeRequestSchema(Schema):
    data = fields.Nested(PasswordChangeSchema, required=True)
