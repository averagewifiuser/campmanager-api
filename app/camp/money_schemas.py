from apiflask import Schema
from marshmallow import fields, validate


class ReasonSchema(Schema):
    reason = fields.String(required=True, validate=validate.Length(min=1, max=500))


class ReasonRequestSchema(Schema):
    data = fields.Nested(ReasonSchema, required=True)
