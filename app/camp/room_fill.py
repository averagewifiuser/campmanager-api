"""Putting campers in rooms: into one chosen room, or spread across many."""

import re
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional, Tuple

from app.extensions import db

from .models import Church, Registration, Room, RoomAllocation

ANYONE = 'other'


def in_order(rooms: Iterable[Room]) -> List[Room]:
    """Rooms the way people count them: 2 comes before 10."""
    return sorted(rooms, key=lambda room: [_counted(part) for part in (room.hostel_name, room.block, room.room_number)])


def _counted(text: Optional[str]) -> List[Tuple[int, int, str]]:
    return [(0, int(part), '') if part.isdecimal() else (1, 0, part.lower())
            for part in re.split(r'(\d+)', text or '') if part]


# --- Suggesting -----------------------------------------------------------------------

def suggest(camp_id: str, camper_ids: List[str], hostel: Optional[str] = None) -> Dict[str, Any]:
    """
    Who could go where. Nothing is saved.

    Churches stay together, then similar ages, filling one room before starting the next.
    """
    rooms = Room.query.filter_by(camp_id=camp_id)
    if hostel:
        rooms = rooms.filter_by(hostel_name=hostel)
    rooms = in_order(rooms)
    living_there = _sexes_by_room(camp_id)
    campers, left_out = _needing_a_room(camp_id, camper_ids)
    placed: Dict[str, List[Registration]] = {}
    for sex in ('female', 'male'):
        waiting = [camper for camper in campers if camper.sex == sex]
        for room in _rooms_for(sex, rooms, living_there, placed):
            bed_count = room.get_available_capacity()
            if waiting and bed_count:
                placed[room.id], waiting = waiting[:bed_count], waiting[bed_count:]
        left_out += [_left_out(camper, 'No bed is left') for camper in waiting]
    left_out += [_left_out(camper, 'Choose a room by hand') for camper in campers if camper.sex == ANYONE]
    return {
        'rooms': [{
            'room_id': room.id,
            'name': room.full_name,
            'campers': [{'id': camper.id, 'name': camper.full_name, 'age': camper.age} for camper in placed[room.id]],
        } for room in rooms if room.id in placed],
        'left_out': left_out,
    }


def _needing_a_room(camp_id: str, camper_ids: List[str]) -> Tuple[List[Registration], List[Dict[str, str]]]:
    """The campers in the order they fill rooms, and those who cannot be given one."""
    campers = Registration.query.join(Church, Church.id == Registration.church_id).filter(
        Registration.camp_id == camp_id, Registration.id.in_(camper_ids)
    ).order_by(Church.name, Church.id, Registration.age, Registration.surname, Registration.id).all()
    housed = _with_rooms(camper_ids)
    ready, left_out = [], []
    for camper in campers:
        if camper.status != Registration.REGISTERED:
            left_out.append(_left_out(camper, 'Not registered'))
        elif camper.id in housed:
            left_out.append(_left_out(camper, 'Already has a room'))
        else:
            ready.append(camper)
    return ready, left_out


def _left_out(camper: Registration, reason: str) -> Dict[str, str]:
    return {'id': camper.id, 'name': camper.full_name, 'reason': reason}


def _rooms_for(sex: str, rooms: List[Room], living_there: Dict[str, set], placed: Dict[str, Any]) -> List[Room]:
    """Rooms kept for this sex first, then rooms for anyone that would not end up mixed."""
    own = [room for room in rooms if room.room_gender == sex]
    shared = [room for room in rooms if room.room_gender == ANYONE
              and room.id not in placed and living_there[room.id] <= {sex}]
    return own + shared


def _sexes_by_room(camp_id: str) -> Dict[str, set]:
    sexes = defaultdict(set)
    for room_id, sex in db.session.query(RoomAllocation.room_id, Registration.sex).join(
        Registration, Registration.id == RoomAllocation.registration_id
    ).filter(RoomAllocation.camp_id == camp_id, RoomAllocation.is_active.is_(True)):
        sexes[room_id].add(sex)
    return sexes


def _with_rooms(camper_ids: List[str]) -> set:
    return {camper_id for camper_id, in db.session.query(RoomAllocation.registration_id).filter(
        RoomAllocation.registration_id.in_(camper_ids), RoomAllocation.is_active.is_(True))}


# --- Saving ---------------------------------------------------------------------------

def place(camp_id: str, placements: List[Dict[str, Any]], user_id: str, notes: Optional[str] = None) -> List[RoomAllocation]:
    """
    Put campers in rooms. Everyone gets their bed, or nobody does and the reason is raised.

    ``placements`` is a list of ``{'room_id', 'registration_ids'}``.
    """
    camper_ids = [camper_id for one in placements for camper_id in one['registration_ids']]
    if len(set(camper_ids)) != len(camper_ids):
        raise ValueError('Someone is on that list twice')
    rooms = _locked_rooms(camp_id, [one['room_id'] for one in placements])
    campers = {camper.id: camper for camper in Registration.query.filter(
        Registration.id.in_(camper_ids), Registration.camp_id == camp_id, Registration.status == Registration.REGISTERED
    ).order_by(Registration.id).with_for_update()}
    if len(campers) != len(camper_ids):
        raise ValueError('One of those campers is not registered in this camp')
    for camper_id in _with_rooms(camper_ids):
        raise ValueError(f'{campers[camper_id].full_name} already has a room')
    allocations = []
    for one in placements:
        people = [campers[camper_id] for camper_id in one['registration_ids']]
        _check_fit(rooms[one['room_id']], people)
        allocations += [RoomAllocation(
            room_id=one['room_id'], registration_id=person.id, camp_id=camp_id, allocated_by=user_id, notes=notes,
        ) for person in people]
    db.session.add_all(allocations)
    db.session.flush()
    saved_ids = [allocation.id for allocation in allocations]
    db.session.commit()
    return _with_details(saved_ids)


def _locked_rooms(camp_id: str, room_ids: List[str]) -> Dict[str, Room]:
    """Locked, in one fixed order, so two people cannot both give out the last bed."""
    if len(set(room_ids)) != len(room_ids):
        raise ValueError('A room is on that list twice')
    rooms = {room.id: room for room in Room.query.filter(
        Room.id.in_(room_ids), Room.camp_id == camp_id
    ).order_by(Room.id).populate_existing().with_for_update()}
    if len(rooms) != len(room_ids):
        raise ValueError('Room not found')
    return rooms


def _check_fit(room: Room, people: List[Registration]) -> None:
    if room.is_damaged:
        raise ValueError(f'{room.full_name} is out of use')
    free = room.get_available_capacity()
    if len(people) > free:
        raise ValueError(f'{room.full_name} has {free} free beds, and {len(people)} campers were chosen')
    for person in people:
        if ANYONE not in (room.room_gender, person.sex) and room.room_gender != person.sex:
            raise ValueError(f'{room.full_name} is for {room.room_gender} campers, and {person.full_name} is {person.sex}')


def _with_details(allocation_ids: List[str]) -> List[RoomAllocation]:
    """Read back with each camper and room, so telling them takes one query and not one each."""
    return RoomAllocation.query.filter(RoomAllocation.id.in_(allocation_ids)).options(
        db.joinedload(RoomAllocation.room), db.joinedload(RoomAllocation.registration).joinedload(Registration.camp)
    ).all()
