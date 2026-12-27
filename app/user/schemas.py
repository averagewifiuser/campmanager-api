from apiflask import Schema
from marshmallow import fields, validate
from app._shared.schemas import BaseResponseSchema


# User Schemas
class UserRegistrationSchema(Schema):
    """Schema for user registration"""
    email = fields.Email(required=True)
    password = fields.String(required=True, validate=validate.Length(min=8))
    full_name = fields.String(required=True, validate=validate.Length(min=2))
    role = fields.String(validate=validate.OneOf(['camp_manager', 'volunteer']))
    camp_id = fields.String(required=True)
    permissions = fields.List(fields.String(), required=False, allow_none=True)


class UserLoginSchema(Schema):
    """Schema for user login"""
    email = fields.Email(required=True)
    password = fields.String(required=True)


class UserResponseSchema(BaseResponseSchema):
    """Schema for user response"""
    email = fields.Email()
    full_name = fields.String()
    role = fields.String()
    page_permissions = fields.List(fields.String())


# Specific Request Wrappers
class UserRegistrationRequestSchema(Schema):
    """Wrapper for user registration request"""
    data = fields.Nested(UserRegistrationSchema, required=True)


class UserLoginRequestSchema(Schema):
    """Wrapper for user login request"""
    data = fields.Nested(UserLoginSchema, required=True)


class UserResponseWrapperSchema(Schema):
    """Wrapper for user response"""
    data = fields.Nested(UserResponseSchema, required=True)


class ProfileUpdateSchema(Schema):
    """What a person may change about themselves. Their role is not on this list."""
    email = fields.Email()
    full_name = fields.String(validate=validate.Length(min=2, max=255))


class ProfileUpdateRequestSchema(Schema):
    data = fields.Nested(ProfileUpdateSchema, required=True)


class PasswordChangeSchema(Schema):
    current_password = fields.String(required=True)
    new_password = fields.String(required=True, validate=validate.Length(min=8))


class PasswordChangeRequestSchema(Schema):
    data = fields.Nested(PasswordChangeSchema, required=True)
