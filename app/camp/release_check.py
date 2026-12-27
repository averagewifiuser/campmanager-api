"""Read-only checks to run against the live database before and after a release."""

from typing import Dict, List

from app.extensions import db
from app.user.models import User

from .models import Camp, CampWorker, Financial, Payment, Registration
from .money import counted_twice

COUNTED_MODELS = (User, Camp, CampWorker, Registration, Payment, Financial)


def staff_without_a_camp() -> List[User]:
    """Accounts that belong to no camp, and so can open none once access is enforced."""
    return User.query.outerjoin(CampWorker, CampWorker.user_id == User.id).filter(
        CampWorker.id.is_(None)
    ).order_by(User.email).all()


def totals() -> Dict[str, str]:
    """Row counts and money totals, to compare before and after a migration."""
    figures = {model.__tablename__: str(db.session.query(model.id).count()) for model in COUNTED_MODELS}
    for model in (Payment, Financial):
        total = db.session.query(db.func.coalesce(db.func.sum(model.amount), 0)).scalar()
        figures[f'{model.__tablename__} amount'] = str(total)
    return figures


def report() -> str:
    """The whole check as text."""
    lines = ['Totals'] + [f'  {name}: {value}' for name, value in totals().items()]
    lines.append('Accounts that belong to no camp (they will not be able to open any)')
    lines += [f'  {user.full_name} <{user.email}> {user.role}' for user in staff_without_a_camp()] or ['  none']
    lines.append('Overpayments counted twice, by camp')
    for camp in Camp.query.order_by(Camp.start_date).all():
        pairs = counted_twice(camp.id)
        extra = sum(pair['repeat']['amount'] for pair in pairs)
        lines.append(f'  {camp.name}: {len(pairs)} entries, {extra:.2f}')
    return '\n'.join(lines)
