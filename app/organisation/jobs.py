"""The jobs a volunteer can be given, and the pages each one opens."""

from typing import Iterable, List, Optional

JOB_PERMISSIONS = {
    'gate': ('check_in',),
    'rooms': ('rooms', 'room_allocations'),
    'kitchen': ('food', 'food_allocations'),
    'finance': ('payments', 'financials', 'pledges'),
    'shop': ('inventory', 'purchases'),
}

# Every page permission. 'registrations' belongs to no job: it is given by hand.
PAGE_PERMISSIONS = ('registrations',) + tuple(
    permission for permissions in JOB_PERMISSIONS.values() for permission in permissions
)


def pages_for(job: Optional[str], permissions: Optional[Iterable[str]]) -> List[str]:
    """The pages a volunteer can open. A named job decides; otherwise their own list does."""
    return list(JOB_PERMISSIONS[job] if job else permissions or ())
