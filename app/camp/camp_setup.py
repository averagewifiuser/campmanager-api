"""Starting a camp from an earlier one, and deleting one that was never used."""

from app._shared.api_errors import ValidationError
from app.extensions import db

from .audit import record_change
from .models import (
    Camp,
    CampWorker,
    Category,
    Church,
    CustomField,
    Financial,
    Food,
    Inventory,
    Payment,
    Pledge,
    Purchase,
    Registration,
    RegistrationLink,
    Room,
)

COPIED_FIELDS = {
    Category: ('name', 'discount_percentage', 'discount_amount', 'is_default'),
    CustomField: ('field_name', 'field_type', 'is_required', 'options', 'order'),
    Room: ('hostel_name', 'block', 'room_number', 'room_capacity', 'extra_beds', 'room_gender', 'is_special_room'),
}
# Things a camp must not have if it is to be deleted
RECORDS_TO_KEEP = (Registration, Payment, Financial, Pledge, Purchase)
SETUP_MODELS = (RegistrationLink, Category, CustomField, Room, Food, Inventory, CampWorker)


def copy_setup(source_id: str, camp: Camp) -> None:
    """Copy categories, questions and rooms. Campers and money are never copied."""
    source = Camp.query.filter_by(id=source_id, organisation_id=camp.organisation_id).first()
    if source is None:
        raise ValidationError('Choose one of your camps to copy from')
    for model, names in COPIED_FIELDS.items():
        for record in model.query.filter_by(camp_id=source.id):
            db.session.add(model(camp_id=camp.id, **{name: getattr(record, name) for name in names}))


def delete_unused_camp(camp: Camp) -> None:
    """Delete a camp that has no campers and no money, with its set-up."""
    if any(model.query.filter_by(camp_id=camp.id).first() for model in RECORDS_TO_KEEP):
        raise ValueError('This camp has campers or money recorded, so it cannot be deleted. Close it instead.')
    for model in SETUP_MODELS:
        model.query.filter_by(camp_id=camp.id).delete()
    # The churches stay with the organisation
    Church.query.filter_by(camp_id=camp.id).update({'camp_id': None})
    record_change('camp.delete', camp, organisation_id=camp.organisation_id, before={'name': camp.name})
    db.session.flush()
    db.session.expire(camp)
    db.session.delete(camp)
    db.session.commit()
