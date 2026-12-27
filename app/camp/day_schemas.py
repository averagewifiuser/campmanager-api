"""Request shapes for the days of the camp: meals, rooms in bulk, and the program."""

from apiflask import Schema
from marshmallow import fields, validate

from .people_schemas import ChosenCampersSchema
from .program import SESSION_KINDS

SHORT = validate.Length(min=1, max=100)
MOST_ROOMS = 500


class ServeSchema(Schema):
    food_id = fields.String(required=True)
    text = fields.String(required=True, validate=validate.Length(min=1, max=1000))


class NewRoomSchema(Schema):
    hostel_name = fields.String(required=True, validate=SHORT)
    block = fields.String(validate=SHORT, allow_none=True)
    room_number = fields.String(required=True, validate=validate.Length(min=1, max=20))
    room_gender = fields.String(required=True, validate=validate.OneOf(('male', 'female', 'other')))
    room_capacity = fields.Integer(required=True, validate=validate.Range(min=1, max=200))
    extra_beds = fields.Integer(load_default=0, validate=validate.Range(min=0, max=200))


class RoomBatchSchema(Schema):
    rooms = fields.List(
        fields.Nested(NewRoomSchema), required=True, validate=validate.Length(min=1, max=MOST_ROOMS)
    )
    preview = fields.Boolean(load_default=False)


class SuggestRoomsSchema(ChosenCampersSchema):
    hostel_name = fields.String(validate=SHORT, allow_none=True)


class PlacementSchema(ChosenCampersSchema):
    room_id = fields.String(required=True)


class FillRoomsSchema(Schema):
    rooms = fields.List(
        fields.Nested(PlacementSchema), required=True, validate=validate.Length(min=1, max=MOST_ROOMS)
    )


class SessionSchema(Schema):
    title = fields.String(required=True, validate=validate.Length(min=1, max=255))
    kind = fields.String(required=True, validate=validate.OneOf(SESSION_KINDS))
    starts_at = fields.NaiveDateTime(required=True)
    ends_at = fields.NaiveDateTime(required=True)
    venue = fields.String(validate=validate.Length(max=255), allow_none=True)
    audience = fields.String(validate=validate.Length(max=255), allow_none=True)
    notes = fields.String(validate=validate.Length(max=2000), allow_none=True)
