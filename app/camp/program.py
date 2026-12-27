"""The camp program: what happens when, and where."""

from typing import Any, Dict, List

from app._shared.api_errors import NotFoundError, ValidationError
from app.extensions import db

from .people_models import ProgramSession

SESSION_KINDS = ('service', 'teaching', 'workshop', 'activity', 'meal', 'free_time')


def list_sessions(camp_id: str) -> List[Dict[str, Any]]:
    sessions = ProgramSession.query.filter_by(camp_id=camp_id).order_by(
        ProgramSession.starts_at, ProgramSession.title
    )
    return [session.to_dict() for session in sessions]


def add_session(camp_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
    session = ProgramSession(camp_id=camp_id, **data)
    _check_times(session)
    db.session.add(session)
    db.session.commit()
    return session.to_dict()


def edit_session(camp_id: str, session_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
    session = _session(camp_id, session_id)
    for name, value in data.items():
        setattr(session, name, value)
    _check_times(session)
    db.session.commit()
    return session.to_dict()


def delete_session(camp_id: str, session_id: str) -> None:
    db.session.delete(_session(camp_id, session_id))
    db.session.commit()


def _check_times(session: ProgramSession) -> None:
    if session.ends_at <= session.starts_at:
        raise ValidationError('The end time must be after the start time')


def _session(camp_id: str, session_id: str) -> ProgramSession:
    session = ProgramSession.query.filter_by(id=session_id, camp_id=camp_id).first()
    if session is None:
        raise NotFoundError('Session not found')
    return session
