"""Find a camper from whatever was scanned or typed at a desk."""

import json
import re
from typing import Iterable, Optional

from .models import Registration

RECORD_ID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', re.IGNORECASE)


def camper_from_text(text: str, camp_ids: Iterable[str]) -> Optional[Registration]:
    """
    Look a camper up inside the given camps.

    Accepts every form in circulation: the JSON printed on camper cards, the web address
    in emailed QR codes, and a typed camper code.
    """
    text = (text or '').strip()
    in_camps = Registration.query.filter(Registration.camp_id.in_(list(camp_ids)))
    record_id = _record_id(text)
    if record_id:
        return in_camps.filter(Registration.id == record_id).first()
    if not text:
        return None
    return in_camps.filter(
        Registration.camper_code == text.upper()
    ).order_by(Registration.registration_date.desc()).first()


def _record_id(text: str) -> Optional[str]:
    if text.startswith('{'):
        try:
            card = json.loads(text)
        except json.JSONDecodeError:
            return None
        return str(card.get('camperId') or card.get('camper_id') or '') or None
    match = RECORD_ID.search(text)
    return match.group(0).lower() if match else None
