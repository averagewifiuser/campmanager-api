"""
Camper payments and the camp's ledger.

One receipt is one income row in the ledger plus one payment row per camper it covers, all
sharing a reference number. Money is counted once: the ledger row holds everything that was
received, and the payment rows say whose balance it went to.
"""

import random
import string
from collections import defaultdict
from datetime import datetime, timezone
from decimal import ROUND_DOWN, Decimal
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import func

from app._shared.api_errors import ConflictError, NotFoundError, ValidationError
from app.extensions import db
from app.user.models import User

from .audit import record_change
from .models import Financial, Payment, Registration, registration_payments
from .payment_messages import notify_payment

CENT = Decimal('0.01')
TRANSACTION_TYPES = ('income', 'expense')
LEDGER_CATEGORIES = (
    'offering', 'sales', 'donation', 'camp_payment', 'camp_expense', 'pledge', 'other',
)
# 'check' is the ledger form's word, 'cheque' the payment form's; past rows hold both.
PAYMENT_METHODS = ('cash', 'check', 'cheque', 'momo', 'bank_transfer', 'card', 'other')
LEDGER_REQUIRED = (
    'amount', 'received_by', 'transaction_type', 'transaction_category', 'date',
    'description', 'payment_method',
)
LEDGER_EDITABLE = LEDGER_REQUIRED + ('approved_by',)

# How the old version labelled the second row it wrote for one overpayment.
COUNTED_TWICE_PREFIX = 'Overflow of Camp payment for ref '


# --- Payments -------------------------------------------------------------------------

def camp_payments(camp_id: str) -> List[Dict[str, Any]]:
    """Every payment in a camp, newest first, with the names of who took them."""
    payments = Payment.query.filter_by(camp_id=camp_id).order_by(
        Payment.payment_date.desc()
    ).all()
    return _payments_view(payments)


def record_payment(camp_id: str, data: Dict[str, Any], user: User) -> List[Dict[str, Any]]:
    """Record money received for one or more campers."""
    amount = _money(data['amount'])
    campers = _lock_campers(camp_id, data['registration_ids'])
    if any(camper.status == Registration.CANCELLED for camper in campers):
        raise ValidationError('One of those campers has cancelled')
    balances = {camper.id: _balance(camper) for camper in campers}
    shares, extra = share_out(amount, balances)

    entry = _receipt_entry(camp_id, amount, extra, data['payment_channel'], user)
    db.session.add(entry)
    payments = []
    for camper in campers:
        if shares[camper.id] > 0:
            payment = _payment(entry, shares[camper.id], data)
            payment.registrations.append(camper)
            payments.append((payment, camper))
    extras = [_payment(entry, extra, {**data, 'payment_metadata': {'extra': True}})] if extra else []
    db.session.add_all([payment for payment, _ in payments] + extras)
    db.session.flush()
    for camper in campers:
        camper.has_paid = camper.is_fully_paid()
    db.session.commit()

    for payment, camper in payments:
        notify_payment(camper, float(payment.amount))
    return _payments_view([payment for payment, _ in payments] + extras)


def share_out(amount: Decimal, balances: Dict[str, Decimal]) -> Tuple[Dict[str, Decimal], Decimal]:
    """
    Split a payment by what each camper owes. Returns each share and any money left over.

    Nobody is given more than they owe, and the shares plus the extra always add up to the
    amount exactly: cents lost to rounding go to the campers who still owe the most.
    """
    owed = {key: max(balance, Decimal('0')) for key, balance in balances.items()}
    total_owed = sum(owed.values(), Decimal('0'))
    if amount >= total_owed:
        return owed, amount - total_owed
    shares = {
        key: (amount * balance / total_owed).quantize(CENT, rounding=ROUND_DOWN)
        for key, balance in owed.items()
    }
    missing_cents = int((amount - sum(shares.values())) / CENT)
    still_owing = sorted(owed, key=lambda key: owed[key] - shares[key], reverse=True)
    for key in still_owing[:missing_cents]:
        shares[key] += CENT
    return shares, Decimal('0')


def void_receipt(payment_id: str, reason: str, user: User) -> List[Dict[str, Any]]:
    """
    Cancel a receipt recorded by mistake, for every camper it covered.

    Nothing is erased: the rows stay, marked as void, and stop counting.
    """
    chosen = Payment.query.filter_by(id=payment_id).first()
    if chosen is None:
        raise NotFoundError('Payment not found')
    reason = _reason(reason)
    payments = _receipt_payments(chosen)
    campers = _lock_campers(chosen.camp_id, _camper_ids(payments))
    db.session.refresh(chosen)
    if chosen.is_void:
        raise ConflictError('This payment is already void')

    for payment in payments:
        payment.is_void = True
        payment.void_reason = reason
        payment.voided_by = user.id
        payment.voided_at = _now()
        record_change('payment.void', payment, reason=reason, before={'amount': payment.amount})
    for entry in _receipt_entries(chosen):
        _mark_deleted(entry, reason, user)
    db.session.flush()
    for camper in campers:
        camper.has_paid = camper.is_fully_paid()
    db.session.commit()
    return _payments_view(payments)


def _lock_campers(camp_id: str, ids: Iterable[str]) -> List[Registration]:
    """Lock campers in a fixed order so two payments at once cannot both fill one balance."""
    wanted = set(ids)
    if not wanted:
        return []
    campers = Registration.query.filter(
        Registration.camp_id == camp_id, Registration.id.in_(wanted)
    ).order_by(Registration.id).populate_existing().with_for_update().all()
    if len(campers) != len(wanted):
        raise ValidationError('One of those campers is not in this camp')
    return campers


def _balance(camper: Registration) -> Decimal:
    return Decimal(str(camper.get_outstanding_balance())).quantize(CENT)


def _receipt_entry(camp_id, amount, extra, channel, user) -> Financial:
    description = 'Payment for camp registration'
    if extra:
        description += f' (includes {extra} more than was owed)'
    return Financial(
        camp_id=camp_id,
        amount=amount,
        received_by=user.id,
        transaction_type='income',
        transaction_category='camp_payment',
        description=description,
        reference_number=new_reference(),
        payment_method=channel,
        recorded_by=user.id,
        approved_by=user.id,
    )


def _payment(entry: Financial, amount: Decimal, data: Dict[str, Any]) -> Payment:
    return Payment(
        camp_id=entry.camp_id,
        amount=amount,
        payment_channel=data['payment_channel'],
        recorded_by=entry.recorded_by,
        payment_reference=entry.reference_number,
        payment_metadata=data.get('payment_metadata'),
    )


def _receipt_payments(payment: Payment) -> List[Payment]:
    if not payment.payment_reference:
        return [payment]
    return Payment.query.filter_by(
        camp_id=payment.camp_id, payment_reference=payment.payment_reference, is_void=False
    ).all() or [payment]


def _receipt_entries(payment: Payment) -> List[Financial]:
    """The ledger rows of a receipt, including the second row old overpayments wrote."""
    if not payment.payment_reference:
        return []
    return Financial.query.filter(
        Financial.camp_id == payment.camp_id,
        Financial.is_deleted.is_(False),
        db.or_(
            Financial.reference_number == payment.payment_reference,
            Financial.description == COUNTED_TWICE_PREFIX + payment.payment_reference,
        ),
    ).all()


def _camper_ids(payments: Iterable[Payment]) -> set:
    return {camper.id for payment in payments for camper in payment.registrations}


def _payments_view(payments: List[Payment]) -> List[Dict[str, Any]]:
    names = staff_names(payment.recorded_by for payment in payments)
    campers = _campers_by_payment([payment.id for payment in payments])
    return [{
        **payment.to_dict(),
        'recorded_by': names.get(payment.recorded_by, payment.recorded_by),
        'registrations': campers[payment.id],
    } for payment in payments]


def _campers_by_payment(payment_ids: List[str]) -> Dict[str, List[Dict[str, Any]]]:
    """Who each payment is for, using one query for all of them."""
    campers = defaultdict(list)
    rows = db.session.query(
        registration_payments.c.payment_id, Registration.id, Registration.surname, Registration.last_name
    ).join(Registration, Registration.id == registration_payments.c.registration_id).filter(
        registration_payments.c.payment_id.in_(payment_ids)
    )
    for payment_id, camper_id, surname, last_name in rows:
        campers[payment_id].append({'id': camper_id, 'camper_name': f'{surname} {last_name}'})
    return campers


# --- Ledger ---------------------------------------------------------------------------

def ledger(camp_id: str, deleted: bool = False) -> List[Dict[str, Any]]:
    """
    The camp's ledger, or only the entries that were deleted.

    Newest day first. Within a day the last one added is on top, because entries typed in by
    hand have a day but no time.
    """
    entries = Financial.query.filter_by(camp_id=camp_id, is_deleted=deleted).order_by(
        func.date(Financial.date).desc(), Financial.created_at.desc()
    ).all()
    return ledger_view(entries)


def ledger_view(entries: List[Financial]) -> List[Dict[str, Any]]:
    """Entries as shown to people: names in place of the IDs that are stored."""
    names = staff_names(
        person for entry in entries
        for person in (entry.received_by, entry.recorded_by, entry.approved_by, entry.deleted_by)
    )
    from_payments = _with_live_payment(entries)
    views = [entry.to_dict() for entry in entries]
    for view in views:
        view['from_payment'] = view['reference_number'] in from_payments
        for field in ('received_by', 'recorded_by', 'approved_by', 'deleted_by'):
            view[field] = names.get(view[field], view[field])
    return views


def _with_live_payment(entries: List[Financial]) -> set:
    """References of the entries a camper payment made. Those are undone by voiding the payment."""
    return {
        reference for (reference,) in db.session.query(Payment.payment_reference).filter(
            Payment.camp_id.in_({entry.camp_id for entry in entries}),
            Payment.payment_reference.in_([entry.reference_number for entry in entries]),
            Payment.is_void.is_(False),
        )
    }


def add_entry(camp_id: str, data: Dict[str, Any], commit: bool = True) -> Financial:
    """Add a ledger entry. Pass ``commit=False`` to save it together with other work."""
    for field in LEDGER_REQUIRED:
        if data.get(field) is None:
            raise ValidationError(f'Missing required field: {field}')
    values = _entry_values(data)
    entry = Financial(
        **values,
        camp_id=camp_id,
        recorded_by=data.get('recorded_by'),
        reference_number=new_reference(),
        is_deleted=False,
    )
    db.session.add(entry)
    if commit:
        db.session.commit()
    return entry


def edit_entry(entry_id: str, data: Dict[str, Any]) -> Financial:
    """Correct a ledger entry and keep what it said before."""
    entry = get_entry(entry_id)
    values = _entry_values({
        field: value for field, value in data.items()
        if field in LEDGER_EDITABLE and value is not None
    })
    before = {field: getattr(entry, field) for field in values}
    if any(before[field] != values[field] for field in ('amount', 'transaction_type') if field in values):
        _refuse_if_receipt(entry)
    for field, value in values.items():
        setattr(entry, field, value)
    record_change('ledger.edit', entry, reason=data.get('reason'), before=before, after=values)
    db.session.commit()
    return entry


def get_entry(entry_id: str) -> Financial:
    """One entry that has not been deleted."""
    entry = Financial.query.filter_by(id=entry_id, is_deleted=False).first()
    if entry is None:
        raise NotFoundError('Financial record not found')
    return entry


def delete_entry(entry_id: str, reason: str, user: User) -> Financial:
    """Take an entry out of the totals. It can be put back."""
    entry = get_entry(entry_id)
    _refuse_if_receipt(entry)
    _mark_deleted(entry, _reason(reason), user)
    db.session.commit()
    return entry


def restore_entry(entry_id: str) -> Financial:
    """Put a deleted entry back into the totals."""
    entry = Financial.query.filter_by(id=entry_id, is_deleted=True).first()
    if entry is None:
        raise NotFoundError('Deleted entry not found')
    if _voided_receipt(entry):
        raise ConflictError('This entry belongs to a voided payment. Record the payment again instead.')
    entry.is_deleted = False
    entry.deleted_by = entry.deleted_at = entry.delete_reason = None
    record_change('ledger.restore', entry, after={'amount': entry.amount})
    db.session.commit()
    return entry


def counted_twice(camp_id: str) -> List[Dict[str, Any]]:
    """
    Overpayments that an earlier version wrote into the ledger twice.

    The first row already holds the whole amount, so the second one inflates income. They
    are only listed; a person decides what to do with each one.
    """
    repeats = Financial.query.filter(
        Financial.camp_id == camp_id,
        Financial.is_deleted.is_(False),
        Financial.description.startswith(COUNTED_TWICE_PREFIX, autoescape=True),
    ).order_by(Financial.date.desc()).all()
    references = [entry.description[len(COUNTED_TWICE_PREFIX):] for entry in repeats]
    originals = {
        entry.reference_number: entry
        for entry in Financial.query.filter(
            Financial.camp_id == camp_id,
            Financial.is_deleted.is_(False),
            Financial.reference_number.in_(references),
        )
    }
    views = {view['id']: view for view in ledger_view([*repeats, *originals.values()])}
    return [
        {'repeat': views[entry.id], 'original': views[originals[reference].id]}
        for entry, reference in zip(repeats, references)
        if reference in originals
    ]


def new_reference() -> str:
    """A receipt number: five letters and five digits."""
    letters = ''.join(random.choices(string.ascii_uppercase, k=5))
    return f'{letters}-{random.randint(0, 99999):05d}'


def staff_names(ids: Iterable[Optional[str]]) -> Dict[str, str]:
    """Names for a set of user IDs, in one query."""
    wanted = {person for person in ids if person}
    if not wanted:
        return {}
    rows = db.session.query(User.id, User.full_name).filter(User.id.in_(wanted))
    return dict(rows.all())


def _refuse_if_receipt(entry: Financial) -> None:
    """A receipt's own row must keep matching the campers it paid for."""
    if _with_live_payment([entry]):
        raise ConflictError('This money came from a camper payment. Void the payment instead.')


def _voided_receipt(entry: Financial) -> bool:
    reference = (entry.description or '').removeprefix(COUNTED_TWICE_PREFIX)
    return Payment.query.filter(
        Payment.camp_id == entry.camp_id,
        Payment.payment_reference.in_([entry.reference_number, reference]),
        Payment.is_void.is_(True),
    ).first() is not None


def _mark_deleted(entry: Financial, reason: str, user: User) -> None:
    entry.is_deleted = True
    entry.delete_reason = reason
    entry.deleted_by = user.id
    entry.deleted_at = _now()
    record_change('ledger.delete', entry, reason=reason, before={'amount': entry.amount})


def _entry_values(data: Dict[str, Any]) -> Dict[str, Any]:
    """Check and tidy the ledger fields present in ``data``."""
    allowed = {
        'transaction_type': TRANSACTION_TYPES,
        'transaction_category': LEDGER_CATEGORIES,
        'payment_method': PAYMENT_METHODS,
    }
    values = {field: data[field] for field in LEDGER_EDITABLE if field in data}
    for field, choices in allowed.items():
        if field in values and values[field] not in choices:
            label = field.replace('_', ' ')
            raise ValidationError(f"Invalid {label}. Must be one of: {', '.join(choices)}")
    if 'amount' in values:
        values['amount'] = _money(values['amount'])
    if isinstance(values.get('date'), str):
        values['date'] = datetime.fromisoformat(values['date'])
    return {
        field: value.strip() if isinstance(value, str) else value
        for field, value in values.items()
    }


def _money(value: Any) -> Decimal:
    amount = Decimal(str(value))
    if not amount.is_finite() or amount <= 0:
        raise ValidationError('Amount must be greater than 0')
    if amount != amount.quantize(CENT):
        raise ValidationError('Amount can have at most two decimal places')
    return amount.quantize(CENT)


def _reason(reason: Optional[str]) -> str:
    reason = (reason or '').strip()
    if not reason:
        raise ValidationError('Say why, so others can understand the change later')
    return reason


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)
