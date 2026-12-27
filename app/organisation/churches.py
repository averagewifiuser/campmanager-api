"""The organisation's list of churches, shared by all of its camps."""

from typing import Any, Dict, List, Optional

from sqlalchemy import func

from app._shared.api_errors import ConflictError, NotFoundError, ValidationError
from app.camp.audit import record_change
from app.camp.models import Church, Registration
from app.extensions import db

PLACE_FIELDS = ('district', 'area', 'region')


def list_churches(organisation_id: str) -> List[Church]:
    """Churches people can pick, without the old copies that were joined together."""
    return Church.query.filter_by(
        organisation_id=organisation_id, merged_into_id=None
    ).order_by(func.lower(Church.name)).all()


def camper_counts(organisation_id: str) -> Dict[str, int]:
    """How many campers each church has ever sent."""
    rows = db.session.query(Registration.church_id, func.count(Registration.id)).join(
        Church, Church.id == Registration.church_id
    ).filter(Church.organisation_id == organisation_id).group_by(Registration.church_id)
    return dict(rows.all())


def add_church(organisation_id: str, data: Dict[str, Any]) -> Church:
    values = _clean(data)
    if _same_church(organisation_id, values):
        raise ConflictError('That church is already on your list')
    church = Church(organisation_id=organisation_id, **values)
    db.session.add(church)
    db.session.commit()
    return church


def add_churches(organisation_id: str, rows: List[Dict[str, Any]]) -> Dict[str, int]:
    """Add a whole list, skipping churches that are already there."""
    added = 0
    for row in rows:
        values = _clean(row)
        if _same_church(organisation_id, values) is None:
            db.session.add(Church(organisation_id=organisation_id, **values))
            db.session.flush()
            added += 1
    db.session.commit()
    return {'added': added, 'skipped': len(rows) - added}


def edit_church(organisation_id: str, church_id: str, data: Dict[str, Any]) -> Church:
    church = get_church(organisation_id, church_id)
    values = _clean({**church.to_dict(), **data})
    same = _same_church(organisation_id, values)
    if same and same.id != church.id:
        raise ConflictError('That church is already on your list')
    for field, value in values.items():
        setattr(church, field, value)
    db.session.commit()
    return church


def delete_church(organisation_id: str, church_id: str) -> None:
    church = get_church(organisation_id, church_id)
    if Registration.query.filter(
        db.or_(Registration.church_id == church.id, Registration.previous_church_id == church.id)
    ).first():
        raise ConflictError('Campers have registered with this church, so it cannot be deleted')
    Church.query.filter_by(merged_into_id=church.id).delete()
    record_change('church.delete', church, organisation_id=organisation_id, before=church.to_dict())
    db.session.delete(church)
    db.session.commit()


def get_church(organisation_id: str, church_id: str) -> Church:
    church = Church.query.filter_by(
        id=church_id, organisation_id=organisation_id, merged_into_id=None
    ).first()
    if church is None:
        raise NotFoundError('Church not found')
    return church


def require_choice(organisation_id: str, church_id: str) -> None:
    """Refuse a church that is not on the organisation's list."""
    if not Church.query.filter_by(
        id=church_id, organisation_id=organisation_id, merged_into_id=None
    ).first():
        raise ValidationError('Choose a church from the list')


def _clean(data: Dict[str, Any]) -> Dict[str, Optional[str]]:
    values = {'name': data['name'].strip()}
    for field in PLACE_FIELDS:
        values[field] = (data.get(field) or '').strip() or None
    return values


def _same_church(organisation_id: str, values: Dict[str, Optional[str]]) -> Optional[Church]:
    """A church with this name and place, ignoring capitals."""
    query = Church.query.filter_by(organisation_id=organisation_id, merged_into_id=None)
    for field, value in values.items():
        column = getattr(Church, field)
        query = query.filter(func.lower(func.coalesce(column, '')) == (value or '').lower())
    return query.first()
