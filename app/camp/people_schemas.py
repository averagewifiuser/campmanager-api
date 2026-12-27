from apiflask import Schema
from marshmallow import EXCLUDE, fields, validate

from app._shared.paging import PageQuery

from .models import Registration

SEXES = ('male', 'female', 'other')
NAME = validate.Length(min=1, max=255)
PHONE = validate.Length(min=1, max=20)
MOST_IN_A_GROUP = 50
MOST_CHOSEN = 2000


class PersonSchema(Schema):
    """One person's answers on the sign-up form."""
    surname = fields.String(required=True, validate=NAME)
    middle_name = fields.String(validate=validate.Length(max=255), allow_none=True)
    last_name = fields.String(required=True, validate=NAME)
    age = fields.Integer(required=True, validate=validate.Range(min=1, max=150))
    sex = fields.String(required=True, validate=validate.OneOf(SEXES))
    email = fields.Email(allow_none=True)
    phone_number = fields.String(required=True, validate=PHONE)
    emergency_contact_name = fields.String(required=True, validate=validate.Length(min=2, max=255))
    emergency_contact_phone = fields.String(required=True, validate=PHONE)
    church_id = fields.String(required=True)
    category_id = fields.String(required=True)
    custom_field_responses = fields.Dict(keys=fields.String(), values=fields.Raw())


class PersonEditSchema(PersonSchema):
    """Used with partial=True. Payment, arrival and status have their own routes."""
    class Meta:
        unknown = EXCLUDE


class SignUpSchema(Schema):
    people = fields.List(
        fields.Nested(PersonSchema), required=True, validate=validate.Length(min=1, max=MOST_IN_A_GROUP)
    )
    group_name = fields.String(validate=NAME, allow_none=True)
    payer_name = fields.String(validate=NAME, allow_none=True)
    payer_phone = fields.String(validate=PHONE, allow_none=True)
    offer = fields.String(allow_none=True)


class WaitlistSchema(Schema):
    name = fields.String(required=True, validate=validate.Length(min=2, max=255))
    phone = fields.String(required=True, validate=PHONE)


class CamperQuery(PageQuery):
    q = fields.String()
    status = fields.String(validate=validate.OneOf(
        (Registration.REGISTERED, Registration.PENDING, Registration.CANCELLED)
    ))
    church_id = fields.String()
    category_id = fields.String()
    group_id = fields.String()
    sex = fields.String(validate=validate.OneOf(SEXES))
    checked_in = fields.Boolean()
    has_room = fields.Boolean()
    payment = fields.String(validate=validate.OneOf(('paid', 'owing')))


    sort = fields.String(validate=validate.OneOf(('newest', 'name', 'church')))


class DeskQuery(PageQuery):
    q = fields.String(required=True, validate=validate.Length(min=1, max=1000))
    church_id = fields.String()


class GroupQuery(PageQuery):
    q = fields.String()
    payment = fields.String(validate=validate.OneOf(('owing',)))


class CheckInSchema(Schema):
    has_checked_in = fields.Boolean(required=True)


class ChosenCampersSchema(Schema):
    """Campers someone ticked. Always a list of IDs, never "everyone", so nobody new is swept in."""
    registration_ids = fields.List(
        fields.String(), required=True, validate=validate.Length(min=1, max=MOST_CHOSEN)
    )


class CheckInManySchema(ChosenCampersSchema):
    has_checked_in = fields.Boolean(required=True)


class CancelSchema(Schema):
    reason = fields.String(validate=validate.Length(max=500), allow_none=True)
