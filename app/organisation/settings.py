"""The organisation's name, colour, logo and message settings."""

import base64
import binascii
from typing import Any, Dict

from app._shared.api_errors import ValidationError
from app.camp.audit import record_change
from app.extensions import db

from .models import Organisation

MAX_LOGO_BYTES = 300 * 1024
# How each allowed picture starts. SVG is left out because it can carry scripts.
LOGO_SIGNATURES = {
    'image/png': b'\x89PNG\r\n\x1a\n',
    'image/jpeg': b'\xff\xd8\xff',
    'image/webp': b'RIFF',
}
READABLE_CONTRAST = 4.5
EDITABLE_FIELDS = ('name', 'colour', 'sms_sender', 'reply_to_email')


def edit_settings(organisation: Organisation, data: Dict[str, Any]) -> Organisation:
    changes = {field: data[field] for field in EDITABLE_FIELDS if field in data}
    if 'colour' in changes and contrast_with_white(changes['colour']) < READABLE_CONTRAST:
        raise ValidationError('White text is hard to read on that colour. Choose a darker one.')
    before = {field: getattr(organisation, field) for field in changes}
    for field, value in changes.items():
        setattr(organisation, field, value)
    record_change('organisation.settings', organisation, organisation_id=organisation.id,
                  before=before, after=changes)
    db.session.commit()
    return organisation


def set_logo(organisation: Organisation, picture: str) -> Organisation:
    """Save a logo sent as base64 text."""
    try:
        content = base64.b64decode(picture.split(',')[-1], validate=True)
    except (binascii.Error, ValueError) as error:
        raise ValidationError('That picture could not be read') from error
    if len(content) > MAX_LOGO_BYTES:
        raise ValidationError('Choose a picture smaller than 300 KB')
    kinds = [kind for kind, start in LOGO_SIGNATURES.items() if content.startswith(start)]
    if not kinds:
        raise ValidationError('Choose a PNG, JPG or WebP picture')
    organisation.logo, organisation.logo_type = content, kinds[0]
    record_change('organisation.logo', organisation, organisation_id=organisation.id)
    db.session.commit()
    return organisation


def remove_logo(organisation: Organisation) -> Organisation:
    organisation.logo = organisation.logo_type = None
    record_change('organisation.logo_removed', organisation, organisation_id=organisation.id)
    db.session.commit()
    return organisation


def contrast_with_white(colour: str) -> float:
    """WCAG contrast ratio of white text on this colour."""
    channels = [int(colour[start:start + 2], 16) / 255 for start in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    luminance = 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
    return 1.05 / (luminance + 0.05)
