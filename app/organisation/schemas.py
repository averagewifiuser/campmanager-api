from apiflask import Schema
from marshmallow import ValidationError, fields, validate, validates_schema

from .jobs import JOB_PERMISSIONS, PAGE_PERMISSIONS
from .models import MANAGER

CUSTOM_JOB = 'custom'
CAMP_JOBS = [*JOB_PERMISSIONS, CUSTOM_JOB]
NAME = validate.Length(min=2, max=255)
PLACE = validate.Length(max=255)


def in_data(schema):
    """Every request body wraps its fields in 'data'"""
    return Schema.from_dict(
        {'data': fields.Nested(schema, required=True)}, name=f'{schema.__name__}Request'
    )


class SettingsSchema(Schema):
    name = fields.String(validate=NAME)
    colour = fields.String(validate=validate.Regexp(r'^#[0-9A-Fa-f]{6}$', error='Use a colour like #1F4E8C'))
    sms_sender = fields.String(validate=validate.Regexp(
        r'^(?=.*[A-Za-z])[A-Za-z0-9 ]{1,11}$', error='Use up to 11 letters and numbers'
    ))
    reply_to_email = fields.Email(allow_none=True)


class LogoSchema(Schema):
    picture = fields.String(required=True, metadata={'description': 'Base64, with or without a data: prefix'})


class JobSchema(Schema):
    job = fields.String(required=True, validate=validate.OneOf(CAMP_JOBS))
    permissions = fields.List(fields.String(validate=validate.OneOf(PAGE_PERMISSIONS)))
    access_ends = fields.Date(allow_none=True)

    @validates_schema
    def custom_job_needs_pages(self, data, **kwargs):
        if data.get('job') == CUSTOM_JOB and not data.get('permissions'):
            raise ValidationError('Choose at least one page', 'permissions')


class NewPersonSchema(JobSchema):
    full_name = fields.String(required=True, validate=NAME)
    contact = fields.String(required=True, validate=validate.Length(min=5, max=255))
    job = fields.String(required=True, validate=validate.OneOf([MANAGER, *CAMP_JOBS]))
    camp_id = fields.String(allow_none=True)

    @validates_schema
    def contact_is_an_address(self, data, **kwargs):
        if '@' in data.get('contact', ''):
            validate.Email(error='Enter a full email address')(data['contact'].strip())


class ManagerSchema(Schema):
    is_manager = fields.Boolean(required=True)


class ContactSchema(Schema):
    contact = fields.String(required=True, validate=validate.Length(min=5, max=255))


class ChurchSchema(Schema):
    name = fields.String(required=True, validate=NAME)
    district = fields.String(allow_none=True, validate=PLACE)
    area = fields.String(allow_none=True, validate=PLACE)
    region = fields.String(allow_none=True, validate=PLACE)


class ChurchListSchema(Schema):
    churches = fields.List(fields.Nested(ChurchSchema), required=True, validate=validate.Length(min=1, max=1000))
