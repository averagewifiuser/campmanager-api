from apiflask import Schema
from marshmallow import EXCLUDE, fields, validate


class CodeRequest(Schema):
    camper_code = fields.String(required=True, validate=validate.Length(min=1, max=20))
    camp_id = fields.String()


class CodeRequestSchema(Schema):
    data = fields.Nested(CodeRequest, required=True)


class CodeVerify(CodeRequest):
    otp_code = fields.String(required=True, validate=validate.Length(min=1, max=20))


class CodeVerifySchema(Schema):
    data = fields.Nested(CodeVerify, required=True)


class CamperUpdate(Schema):
    """
    What a camper may change about their own registration.

    Price, payment, arrival and room are left out on purpose; anything else sent is ignored.
    """
    class Meta:
        unknown = EXCLUDE

    surname = fields.String(validate=validate.Length(min=1, max=255))
    middle_name = fields.String(validate=validate.Length(max=255), allow_none=True)
    last_name = fields.String(validate=validate.Length(min=1, max=255))
    age = fields.Integer(validate=validate.Range(min=1, max=150))
    sex = fields.String(validate=validate.OneOf(['male', 'female', 'other']))
    email = fields.Email(allow_none=True)
    phone_number = fields.String(validate=validate.Length(min=1, max=20))
    emergency_contact_name = fields.String(validate=validate.Length(min=2, max=255))
    emergency_contact_phone = fields.String(validate=validate.Length(min=1, max=20))
    church_id = fields.String()
    custom_field_responses = fields.Dict(keys=fields.String(), values=fields.Raw())


class CamperUpdateRequestSchema(Schema):
    data = fields.Nested(CamperUpdate, required=True)
