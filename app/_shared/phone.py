"""One spelling for each phone number, so the same person is not stored twice."""

import re
from typing import Optional

GHANA_CODE = '233'
LOCAL_DIGITS = 9


def normalise_phone(text: Optional[str]) -> Optional[str]:
    """'+233 24 000 0000' and '024-000-0000' both become '0240000000'. None when it is not a phone."""
    digits = re.sub(r'\D', '', text or '')
    if digits.startswith('00'):
        digits = digits[2:]
    if digits.startswith(GHANA_CODE) and len(digits) == len(GHANA_CODE) + LOCAL_DIGITS:
        return '0' + digits[len(GHANA_CODE):]
    return digits if len(digits) >= LOCAL_DIGITS else None
