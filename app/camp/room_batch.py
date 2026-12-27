"""Adding many rooms at once."""

from typing import Any, Dict, List

from app.extensions import db

from .models import Room


def add_rooms(camp_id: str, rows: List[Dict[str, Any]], preview: bool) -> Dict[str, Any]:
    """
    Add the rooms that are new to this camp and skip the rest.

    With ``preview`` nothing is saved, so people can check the list first.
    """
    seen = {_key(room.hostel_name, room.block, room.room_number)
            for room in Room.query.filter_by(camp_id=camp_id)}
    new, repeated = [], []
    for row in rows:
        key = _key(row['hostel_name'], row.get('block'), row['room_number'])
        (repeated if key in seen else new).append(row)
        seen.add(key)
    if not preview:
        db.session.add_all(Room(camp_id=camp_id, **row) for row in new)
        db.session.commit()
    return {'new': new, 'repeated': repeated, 'beds': sum(row['room_capacity'] for row in new)}


def _key(*parts):
    return tuple((part or '').strip().lower() for part in parts)
