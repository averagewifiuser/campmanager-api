"""The blueprint every route module uses."""

from functools import wraps

from apiflask import APIBlueprint
from flask import jsonify

FIRST_ERROR_STATUS = 400


class Blueprint(APIBlueprint):
    """
    An APIBlueprint whose error replies keep their message.

    APIFlask runs every reply through the success schema, which strips the code and message
    out of errors and leaves people with an empty answer. Errors skip the schema here.
    """

    def output(self, *args, **kwargs):
        apply_schema = super().output(*args, **kwargs)

        def decorator(view):
            @wraps(view)
            def errors_as_they_are(*view_args, **view_kwargs):
                reply = view(*view_args, **view_kwargs)
                if isinstance(reply, tuple) and isinstance(reply[1], int) and reply[1] >= FIRST_ERROR_STATUS:
                    response = jsonify(reply[0])
                    response.status_code = reply[1]
                    return response
                return reply
            return apply_schema(errors_as_they_are)
        return decorator
