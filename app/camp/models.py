from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from sqlalchemy import Text, JSON, String, UniqueConstraint

from app.extensions import db
from app._shared.api_errors import ConflictError
from app._shared.models import BaseModel
from app._shared.one_time_code import HasOneTimeCode

registration_payments = db.Table('registration_payments',
    db.Column('registration_id', String(36), db.ForeignKey('registrations.id'), primary_key=True),
    db.Column('payment_id', String(36), db.ForeignKey('payments.id'), primary_key=True),
    db.Column('created_at', db.DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
)


class Camp(BaseModel):
    """Camp model"""
    __tablename__ = 'camps'
    
    name = db.Column(db.String(255), nullable=False)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
    location = db.Column(db.String(500), nullable=False)
    base_fee = db.Column(db.Numeric(10, 2), nullable=False)
    capacity = db.Column(db.Integer, nullable=False)
    description = db.Column(Text)
    registration_deadline = db.Column(db.DateTime, nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False, server_default='1')
    organisation_id = db.Column(String(36), db.ForeignKey('organisations.id'), nullable=False, index=True)
    allow_unpaid_checkin = db.Column(db.Boolean, default=True, nullable=False, server_default=db.true())
    plates_per_camper = db.Column(db.Integer, default=1, nullable=False, server_default='1')
        
    # Relationships
    organisation = db.relationship('Organisation', back_populates='camps')
    categories = db.relationship('Category', backref='camp', lazy=True, cascade='all, delete-orphan')
    custom_fields = db.relationship('CustomField', backref='camp', lazy=True, cascade='all, delete-orphan')
    registrations = db.relationship('Registration', backref='camp', lazy=True, cascade='all, delete-orphan')
    # expenses = db.relationship('Expense', backref='camp', lazy=True, cascade='all, delete-orphan')
    registration_links = db.relationship('RegistrationLink', backref='camp', lazy=True, cascade='all, delete-orphan')
    
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        if self.is_active is None:
            self.is_active = True

    def to_dict(self, for_api=False):
        return {
            'id': self.id,
            'name': self.name,
            'start_date': self.start_date,
            'end_date': self.end_date,
            'location': self.location,
            'base_fee': self.base_fee,
            'capacity': self.capacity,
            'description': self.description,
            'registration_deadline': self.registration_deadline,
            'is_active': self.is_active,
            'organisation_id': self.organisation_id,
            'allow_unpaid_checkin': self.allow_unpaid_checkin,
            'plates_per_camper': self.plates_per_camper,
            'categories': [category.to_dict(for_api=for_api) for category in self.categories],
            'custom_fields': [custom_field.to_dict(for_api=for_api) for custom_field in self.custom_fields]
        }


class CampWorker(BaseModel):
    """Camp worker model"""
    __tablename__ = 'camp_workers'
    
    user_id = db.Column(String(36), db.ForeignKey('users.id'), nullable=False)
    camp_id = db.Column(String(36), db.ForeignKey('camps.id'), nullable=False)
    # No longer read: memberships say who manages. Kept so an older release can still run.
    role = db.Column(db.Enum('camp_manager', 'volunteer', name='user_roles'), nullable=False)
    job = db.Column(String(20))
    permissions = db.Column(JSON)  # The pages for someone without a named job
    access_ends = db.Column(db.Date)  # Empty means the day the camp ends
    
    # Relationships
    user = db.relationship('User', backref='camp_workers', lazy=True)
    camp = db.relationship('Camp', backref='camp_workers', lazy=True)


class Church(BaseModel):
    """Church model"""
    __tablename__ = 'churches'
    
    name = db.Column(db.String(255), nullable=False)
    district = db.Column(db.String(255), nullable=True)
    area = db.Column(db.String(255), nullable=True)
    region = db.Column(db.String(255), nullable=True)
    # The camp it was first added for. Every camp in the organisation can use it now.
    camp_id = db.Column(String(36), db.ForeignKey('camps.id'))
    organisation_id = db.Column(String(36), db.ForeignKey('organisations.id'), nullable=False, index=True)
    # Set on a copy whose campers were moved to the church it repeats
    merged_into_id = db.Column(String(36), db.ForeignKey('churches.id'))
    
    # Relationships
    registrations = db.relationship(
        'Registration', backref='church', lazy=True, foreign_keys='Registration.church_id'
    )

    __table_args__ = (
        UniqueConstraint('name', 'district', 'area', 'camp_id', name='church_name_district_area_camp_id_unique'),
    )

    def to_dict(self, for_api=False):
        return {
            'id': self.id,
            'name': self.name,
            'district': self.district,
            'area': self.area,
            'region': self.region
        }


class Category(BaseModel):
    """Category model for registration types"""
    __tablename__ = 'categories'
    
    name = db.Column(db.String(255), nullable=False)
    discount_percentage = db.Column(db.Numeric(5, 2), default=0)
    discount_amount = db.Column(db.Numeric(10, 2), default=0)
    camp_id = db.Column(String(36), db.ForeignKey('camps.id'), nullable=False)
    is_default = db.Column(db.Boolean, default=False, nullable=False)
    
    # Relationships
    registrations = db.relationship('Registration', backref='category', lazy=True)

    def to_dict(self, for_api=False):
        return {
            'id': self.id,
            'name': self.name,
            'discount_percentage': self.discount_percentage,
            'discount_amount': self.discount_amount,
            'camp_id': self.camp_id,
            'is_default': self.is_default
        }


class CustomField(BaseModel):
    """Custom field model for dynamic form fields"""
    __tablename__ = 'custom_fields'
    
    field_name = db.Column(db.String(255), nullable=False)
    field_type = db.Column(db.Enum('text', 'number', 'dropdown', 'checkbox', 'date', 
                                  name='field_types'), nullable=False)
    is_required = db.Column(db.Boolean, default=False, nullable=False)
    options = db.Column(JSON)  # For dropdown/checkbox options
    camp_id = db.Column(String(36), db.ForeignKey('camps.id'), nullable=False)
    order = db.Column(db.Integer, default=0, nullable=False)

    def to_dict(self, for_api=False):
        return {
            'id': self.id,
            'field_name': self.field_name,
            'field_type': self.field_type,
            'is_required': self.is_required,
            'options': self.options,
            'camp_id': self.camp_id,
            'order': self.order
        }

class RegistrationLink(BaseModel):
    """Registration link model for category-specific links"""
    __tablename__ = 'registration_links'
    
    camp_id = db.Column(String(36), db.ForeignKey('camps.id'), nullable=False)
    link_token = db.Column(db.String(255), unique=True, nullable=False)
    name = db.Column(db.String(255), nullable=False)
    form_description = db.Column(db.Text, nullable=True, default=None)
    allowed_categories = db.Column(JSON)  # Array of category UUIDs
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    expires_at = db.Column(db.DateTime)
    usage_limit = db.Column(db.Integer)
    usage_count = db.Column(db.Integer, default=0, nullable=False)
    requires_approval = db.Column(db.Boolean, default=False, nullable=False, server_default=db.false())
    fee = db.Column(db.Numeric(10, 2))  # Replaces the camp's fee for people using this link
    question_ids = db.Column(JSON)  # Empty means every question
    created_by = db.Column(String(36), db.ForeignKey('users.id'), nullable=False)
    
    # Relationships
    registrations = db.relationship('Registration', backref='registration_link', lazy=True)
    
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        if not self.link_token:
            self.link_token = self.generate_token()
    
    def generate_token(self):
        """Generate unique token for registration link"""
        import secrets
        import string
        prefix = self.name.lower().replace(' ', '_')[:3] if self.name else 'reg'
        suffix = ''.join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(12))
        return f"{prefix}_{suffix}"
    
    def to_dict(self, for_api=False):
        return {
            'id': self.id,
            'camp_id': self.camp_id,
            'link_token': self.link_token,
            'name': self.name,
            'form_description': self.form_description,
            'allowed_categories': self.allowed_categories,
            'is_active': self.is_active,
            'expires_at': self.expires_at,
            'usage_limit': self.usage_limit,
            'usage_count': self.usage_count,
            'requires_approval': self.requires_approval,
            'fee': self.fee,
            'question_ids': self.question_ids,
            'created_by': self.created_by
        }


def price_for(camp, category, link=None) -> Decimal:
    """What a camper in this category pays: the camp or link fee less the category's discount."""
    fee = Decimal(camp.base_fee if link is None or link.fee is None else link.fee)
    if category.discount_amount and category.discount_amount > 0:
        fee -= Decimal(category.discount_amount)
    elif category.discount_percentage and category.discount_percentage > 0:
        fee -= fee * Decimal(category.discount_percentage) / 100
    return max(fee, Decimal('0')).quantize(Decimal('0.01'))


def paid_by(registration_ids) -> dict:
    """
    What each camper has paid, using one query for all of them.

    A payment linked to several campers is split by what each of them owes, so it is never
    counted in full against everyone it covers.
    """
    paid = {registration_id: 0.0 for registration_id in registration_ids}
    links = registration_payments
    theirs = db.session.query(links.c.payment_id).filter(links.c.registration_id.in_(list(paid)))
    rows = db.session.query(
        links.c.payment_id, links.c.registration_id, Payment.amount, Registration.total_amount
    ).select_from(links).join(Payment, Payment.id == links.c.payment_id).join(
        Registration, Registration.id == links.c.registration_id
    ).filter(Payment.is_void.is_(False), links.c.payment_id.in_(theirs)).all()

    shares = defaultdict(list)
    for payment_id, registration_id, amount, owed in rows:
        shares[payment_id].append((registration_id, float(amount or 0), float(owed or 0)))
    for covered in shares.values():
        total_owed = sum(owed for _, _, owed in covered)
        for registration_id, amount, owed in covered:
            if registration_id in paid:
                paid[registration_id] += amount * (owed / total_owed if total_owed else 1 / len(covered))
    return paid


class Registration(HasOneTimeCode, BaseModel):
    """Registration model"""
    __tablename__ = 'registrations'

    REGISTERED, PENDING, CANCELLED = 'registered', 'pending', 'cancelled'
    
    surname = db.Column(db.String(255), nullable=False)
    middle_name = db.Column(db.String(255), default='')
    last_name = db.Column(db.String(255), nullable=False) 
    age = db.Column(db.Integer, nullable=False)
    sex = db.Column(db.Enum('male', 'female', 'other', name='sex'), nullable=False, default='other')
    email = db.Column(db.String(255))  # Optional
    phone_number = db.Column(db.String(20), nullable=False)
    emergency_contact_name = db.Column(db.String(255), nullable=False)
    emergency_contact_phone = db.Column(db.String(20), nullable=False)
    church_id = db.Column(String(36), db.ForeignKey('churches.id'), nullable=False)
    category_id = db.Column(String(36), db.ForeignKey('categories.id'), nullable=False)
    custom_field_responses = db.Column(JSON)
    total_amount = db.Column(db.Numeric(10, 2), nullable=False)
    has_paid = db.Column(db.Boolean, default=False, nullable=False)
    has_checked_in = db.Column(db.Boolean, default=False, nullable=False)
    camp_id = db.Column(String(36), db.ForeignKey('camps.id'), nullable=False, index=True)
    camper_code = db.Column(db.String(10), nullable=True, default=None)
    registration_link_id = db.Column(String(36), db.ForeignKey('registration_links.id'))
    registration_date = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    otp_code = db.Column(db.String(6), nullable=True, default=None)
    otp_requested = db.Column(db.Boolean, default=False, nullable=False)
    # The two columns above are no longer used; codes are now stored hashed.
    previous_church_id = db.Column(String(36), db.ForeignKey('churches.id'))
    # Only registered campers count in totals, rooms, meals and reports
    status = db.Column(String(20), default=REGISTERED, nullable=False, server_default=REGISTERED)
    group_id = db.Column(String(36), db.ForeignKey('registration_groups.id'))
    checked_in_at = db.Column(db.DateTime)
    checked_in_by = db.Column(String(36), db.ForeignKey('users.id'))
    
    # Relationships
    payments = db.relationship(
        'Payment',
        secondary=registration_payments,
        back_populates='registrations',
        lazy='dynamic'
    )
    
    # __table_args__ = (
    #     UniqueConstraint('email', 'phone_number', 'camp_id', name='registration_email_phone_camp_unique'),
    # )
    
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        if self.registration_date is None:
            self.registration_date = datetime.now(timezone.utc)
    
    def get_total_payments(self):
        """What this camper has paid. See paid_by for how shared payments are split."""
        return paid_by([self.id])[self.id]

    @property
    def full_name(self) -> str:
        return ' '.join(part for part in (self.surname, self.middle_name, self.last_name) if part)

    def require_registered(self):
        """Refuse to act on someone who is waiting for approval or has cancelled."""
        if self.status != self.REGISTERED:
            raise ConflictError(f'{self.surname} {self.last_name} is not registered: {self.status}')

    def get_outstanding_balance(self):
        """Calculate outstanding balance for this registration"""
        return round(float(self.total_amount) - self.get_total_payments(), 2)
    
    def is_fully_paid(self):
        """Check if registration is fully paid"""
        return self.get_outstanding_balance() <= 0

    def to_dict(self, for_api=False, include_payments=False):
        result = {
            'id': self.id,
            'surname': self.surname,
            'middle_name': self.middle_name,
            'last_name': self.last_name,
            'age': self.age,
            'email': self.email,
            'phone_number': self.phone_number,
            'emergency_contact_name': self.emergency_contact_name,
            'emergency_contact_phone': self.emergency_contact_phone,
            'church_id': self.church_id,
            'category_id': self.category_id,
            'custom_field_responses': self.custom_field_responses,
            'total_amount': self.total_amount,
            'has_paid': self.has_paid,
            'has_checked_in': self.has_checked_in,
            'checked_in_at': self.checked_in_at,
            'status': self.status,
            'group_id': self.group_id,
            'camp_id': self.camp_id,
            'camper_code': self.camper_code,
            'sex': self.sex,
            'registration_link_id': self.registration_link_id,
            'registration_date': self.registration_date,
        }
        if include_payments:
            result['total_payments'] = self.get_total_payments()
            result['outstanding_balance'] = self.get_outstanding_balance()
            result['is_fully_paid'] = self.is_fully_paid()
            result['payments'] = [payment.to_dict(for_api=False) for payment in self.payments]
        return result


class Payment(BaseModel):
    """Payment model"""
    __tablename__ = 'payments'
    
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    payment_date = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    payment_channel = db.Column(
        db.Enum('momo', 'cash', 'cheque', 'bank_transfer', 'card', name='payment_channel'), 
        nullable=False
    )
    recorded_by = db.Column(String(36), db.ForeignKey('users.id'), nullable=False)
    payment_reference = db.Column(db.String(100), nullable=True)
    payment_metadata = db.Column(JSON, nullable=True)
    camp_id = db.Column(String(36), db.ForeignKey('camps.id'), nullable=False)
    is_void = db.Column(db.Boolean, default=False, nullable=False, server_default=db.false())
    void_reason = db.Column(db.Text)
    voided_by = db.Column(String(36), db.ForeignKey('users.id', name='fk_payments_voided_by'))
    voided_at = db.Column(db.DateTime)
    
    # Relationships
    registrations = db.relationship(
        'Registration',
        secondary=registration_payments,
        back_populates='payments',
        lazy='dynamic'
    )
    
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        if self.payment_date is None:
            self.payment_date = datetime.now(timezone.utc)
    
    def to_dict(self, for_api=False):
        return {
            'id': self.id,
            'amount': float(self.amount or 0),
            'payment_date': self.payment_date,
            'payment_channel': self.payment_channel,
            'recorded_by': self.recorded_by,
            'payment_reference': self.payment_reference,
            'payment_metadata': self.payment_metadata,
            'is_void': self.is_void,
            'void_reason': self.void_reason,
        }


class Financial(BaseModel):
    __tablename__ = 'financial_transactions'
    
    # Core financial fields
    amount = db.Column(db.Numeric(precision=10, scale=2), nullable=False)
    received_by = db.Column(db.String(100), nullable=False)
    transaction_type = db.Column(db.String(20), nullable=False)  # 'income', 'expense'
    transaction_category = db.Column(db.String(50), nullable=False)  # 'offering', 'sales', etc.
    date = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    
    # Additional important fields
    description = db.Column(db.Text)  # For detailed notes about the transaction
    reference_number = db.Column(db.String(50))  # For tracking/receipts
    payment_method = db.Column(db.String(20))  # 'cash', 'check', 'momo', 'bank_transfer'
    recorded_by = db.Column(String(36), db.ForeignKey('users.id'), nullable=True)
    
    # Optional fields for better tracking
    approved_by = db.Column(db.String(100))  # Who approved this transaction
    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    delete_reason = db.Column(db.Text)
    deleted_by = db.Column(String(36), db.ForeignKey('users.id', name='fk_financials_deleted_by'))
    deleted_at = db.Column(db.DateTime)
    camp_id = db.Column(String(36), db.ForeignKey('camps.id'), nullable=False)


    __table_args__ = (
        UniqueConstraint("reference_number", "camp_id", name="uq_reference_camp"),
    )

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        if self.date is None:
            self.date = datetime.now(timezone.utc)

    
    def to_dict(self):
        return {
            'id': self.id,
            'amount': float(self.amount),
            'received_by': self.received_by,
            'transaction_type': self.transaction_type,
            'transaction_category': self.transaction_category,
            'date': self.date,
            'description': self.description,
            'reference_number': self.reference_number,
            'payment_method': self.payment_method,
            'recorded_by': self.recorded_by,
            'approved_by': self.approved_by,
            'is_deleted': self.is_deleted,
            'delete_reason': self.delete_reason,
            'deleted_by': self.deleted_by,
            'deleted_at': self.deleted_at,
            'camp_id': self.camp_id,
        }

class Inventory(BaseModel):
    __tablename__ = 'inventory'
    
    # Core inventory fields
    cost = db.Column(db.Numeric(precision=10, scale=2), nullable=False)
    name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text)
    inventory_type = db.Column(db.String(20), nullable=False)  # 'shirts', 'hoodies', 'wristbands', etc.
    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    
    # Additional important fields for inventory management
    quantity = db.Column(db.Integer, nullable=False, default=0)
    camp_id = db.Column(String(36), db.ForeignKey('camps.id'), nullable=False)

    def to_dict(self):
        return {
            'id': self.id,
            'cost': float(self.cost),
            'name': self.name,
            'description': self.description,
            'inventory_type': self.inventory_type,
            'is_deleted': self.is_deleted,
            'quantity': self.quantity,
            'camp_id': self.camp_id,
        }


class Purchase(BaseModel):
    __tablename__ = 'purchases'
    
    # Core purchase fields
    amount = db.Column(db.Numeric(precision=10, scale=2), nullable=False)
    purchase_date = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    camp_id = db.Column(String(36), db.ForeignKey('camps.id'), nullable=False)
    items = db.Column(JSON, nullable=False)  # Changed from inventory_ids to items with quantities
    sold_by = db.Column(String(36), db.ForeignKey('users.id'), nullable=False)
    camper_name = db.Column(db.String(255), nullable=True)  # Optional field for camper name
    is_item_supplied = db.Column(db.Boolean, default=False, nullable=True)  # Whether items have been supplied after purchase
    
    # Keep inventory_ids for backward compatibility (will be deprecated)
    inventory_ids = db.Column(db.Text, nullable=True)

    seller = db.relationship('User', lazy='joined')

    def to_dict(self):
        return {
            'id': self.id,
            'amount': float(self.amount),
            'purchase_date': self.purchase_date,
            'camp_id': self.camp_id,
            'items': self.items,
            'sold_by': self.seller.full_name if self.seller else self.sold_by,
            'camper_name': self.camper_name,
            'is_item_supplied': self.is_item_supplied,
            # Include legacy field for backward compatibility
            'inventory_ids': self.inventory_ids,
        }


class Pledge(BaseModel):
    __tablename__ = 'pledges'
    
    # Core pledge fields
    amount = db.Column(db.Numeric(precision=10, scale=2), nullable=False)
    pledge_date = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    camp_id = db.Column(String(36), db.ForeignKey('camps.id'), nullable=False)
    camper_id = db.Column(String(36), db.ForeignKey('registrations.id'), nullable=False)
    status = db.Column(db.String(20), nullable=False)
    fulfilled_amount = db.Column(db.Numeric(precision=10, scale=2), nullable=True, default=0)
    notes = db.Column(db.Text, nullable=True)
    
    # Relationships
    camper = db.relationship('Registration', lazy='joined')
    fulfillments = db.relationship('PledgeFulfillment', backref='pledge', lazy=True, cascade='all, delete-orphan')

    def get_outstanding_balance(self):
        """Calculate outstanding balance for this pledge"""
        return float(self.amount) - float(self.fulfilled_amount)
    
    def get_fulfillment_percentage(self):
        """Calculate fulfillment percentage"""
        if float(self.amount) == 0:
            return 0
        return (float(self.fulfilled_amount) / float(self.amount)) * 100
    
    def is_fully_fulfilled(self):
        """Check if pledge is fully fulfilled"""
        return self.get_outstanding_balance() <= 0
    
    def can_add_fulfillment(self, amount):
        """Check if a fulfillment amount can be added without exceeding pledge amount"""
        return float(self.fulfilled_amount) + float(amount) <= float(self.amount)

    def to_dict(self):
        return {
            'id': self.id,
            'amount': float(self.amount),
            'fulfilled_amount': float(self.fulfilled_amount),
            'outstanding_balance': self.get_outstanding_balance(),
            'fulfillment_percentage': self.get_fulfillment_percentage(),
            'is_fully_fulfilled': self.is_fully_fulfilled(),
            'pledge_date': self.pledge_date,
            'camp_id': self.camp_id,
            'camper_id': self.camper_id,
            'camper_name': f'{self.camper.surname} {self.camper.last_name}',
            'camper_code': self.camper.camper_code,
            'camper_phone_number': self.camper.phone_number,
            'status': self.status,
            'notes': self.notes,
        }


class PledgeFulfillment(BaseModel):
    __tablename__ = 'pledge_fulfillments'
    
    # Core fulfillment fields
    pledge_id = db.Column(String(36), db.ForeignKey('pledges.id'), nullable=False)
    amount = db.Column(db.Numeric(precision=10, scale=2), nullable=False)
    fulfillment_date = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    payment_method = db.Column(db.Enum('momo', 'cash', 'cheque', 'bank_transfer', 'card', name='fulfillment_payment_method'), nullable=False)
    recorded_by = db.Column(String(36), db.ForeignKey('users.id'), nullable=False)
    reference_number = db.Column(db.String(100), nullable=True)
    notes = db.Column(db.Text, nullable=True)
    camp_id = db.Column(String(36), db.ForeignKey('camps.id'), nullable=False)

    def to_dict(self):
        return {
            'id': self.id,
            'pledge_id': self.pledge_id,
            'amount': float(self.amount),
            'fulfillment_date': self.fulfillment_date,
            'payment_method': self.payment_method,
            'recorded_by': self.recorded_by,
            'reference_number': self.reference_number,
            'notes': self.notes,
            'camp_id': self.camp_id,
        }


class Room(BaseModel):
    __tablename__ = "rooms"

    hostel_name = db.Column(db.String(100), nullable=False)
    block = db.Column(db.String(50), nullable=True)
    room_number = db.Column(db.String(20), nullable=False)
    room_capacity = db.Column(db.Integer, default=1)
    is_special_room = db.Column(db.Boolean, default=False)
    extra_beds = db.Column(db.Integer, default=0)
    room_gender = db.Column(db.String(10), nullable=False)  # male, female, other
    is_damaged = db.Column(db.Boolean, default=False)
    misc_info = db.Column(db.Text, nullable=True)
    camp_id = db.Column(String(36), db.ForeignKey('camps.id'), nullable=False)
    adjoining_to = db.Column(String(36), nullable=True, default=None)

    # Relationships
    room_allocations = db.relationship('RoomAllocation', backref='room', lazy='selectin', cascade='all, delete-orphan')

    __table_args__ = (
        UniqueConstraint("hostel_name", "block", "room_number", "camp_id", name="uq_room_number_camp"),
    )

    def __repr__(self):
        return f"<Room {self.hostel_name} {self.block}-{self.room_number}>"

    @property
    def full_name(self) -> str:
        return ', '.join(part for part in (self.hostel_name, self.block, f'Room {self.room_number}') if part)

    def get_current_occupancy(self):
        """Get current number of campers allocated to this room"""
        return sum(1 for allocation in self.room_allocations if allocation.is_active)

    def get_available_capacity(self):
        """Beds that can still be given out. A damaged room has none."""
        if self.is_damaged:
            return 0
        total_capacity = self.room_capacity + self.extra_beds
        current_occupancy = self.get_current_occupancy()
        return max(0, total_capacity - current_occupancy)

    def is_full(self):
        """Check if room is at full capacity"""
        return self.get_available_capacity() == 0

    def to_dict(self, include_allocations=False):
        result = {
            "id": self.id,
            "hostel_name": self.hostel_name,
            "block": self.block,
            "room_number": self.room_number,
            "room_capacity": self.room_capacity,
            "is_special_room": self.is_special_room,
            "extra_beds": self.extra_beds,
            "room_gender": self.room_gender,
            "is_damaged": self.is_damaged,
            "misc_info": self.misc_info,
            "adjoining_to": self.adjoining_to,
            "camp_id": self.camp_id,
            "current_occupancy": self.get_current_occupancy(),
            "available_capacity": self.get_available_capacity(),
            "is_full": self.is_full()
        }
        
        if include_allocations:
            result["allocations"] = [allocation.to_dict() for allocation in self.room_allocations if allocation.is_active]
        
        return result


class RoomAllocation(BaseModel):
    __tablename__ = "room_allocations"

    room_id = db.Column(String(36), db.ForeignKey('rooms.id'), nullable=False)
    registration_id = db.Column(String(36), db.ForeignKey('registrations.id'), nullable=False)
    camp_id = db.Column(String(36), db.ForeignKey('camps.id'), nullable=False)
    allocated_by = db.Column(String(36), db.ForeignKey('users.id'), nullable=False)
    allocation_date = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    notes = db.Column(db.Text, nullable=True)

    # Relationships
    registration = db.relationship('Registration', backref='room_allocation', lazy=True)
    allocator = db.relationship('User', backref='room_allocations', lazy=True)

    __table_args__ = (
        # One room at a time; any number of past ones
        db.Index("uq_one_active_room", "registration_id", unique=True,
                 postgresql_where=db.text("is_active"), sqlite_where=db.text("is_active")),
    )

    def __repr__(self):
        return f"<RoomAllocation {self.registration_id} -> {self.room_id}>"

    def to_dict(self, include_details=False):
        result = {
            "id": self.id,
            "room_id": self.room_id,
            "registration_id": self.registration_id,
            "camp_id": self.camp_id,
            "allocated_by": self.allocated_by,
            "allocation_date": self.allocation_date,
            "is_active": self.is_active,
            "notes": self.notes
        }
        
        if include_details:
            result["room"] = self.room.to_dict() if self.room else None
            result["registration"] = self.registration.to_dict() if self.registration else None
            result["allocator_name"] = self.allocator.full_name if self.allocator else None
        
        return result


class Food(BaseModel):
    __tablename__ = 'foods'
    
    name = db.Column(db.String(100), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    vendor = db.Column(db.String(100), nullable=False)
    date = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    category = db.Column(db.String(50), nullable=False) # Lunch, Supper, Snacks
    camp_id = db.Column(String(36), db.ForeignKey('camps.id'), nullable=False)
    
    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "quantity": self.quantity,
            "vendor": self.vendor,
            "date": self.date,
            "category": self.category,
            "camp_id": self.camp_id,
        }


class FoodAllocation(BaseModel):
    __tablename__ = 'food_allocations'
    
    food_id = db.Column(String(36), db.ForeignKey('foods.id'), nullable=False)
    registration_id = db.Column(String(36), db.ForeignKey('registrations.id'), nullable=False)
    camp_id = db.Column(String(36), db.ForeignKey('camps.id'), nullable=False)
    allocated_by = db.Column(String(36), db.ForeignKey('users.id'), nullable=False)
    allocation_date = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "food_id": self.food_id,
            "registration_id": self.registration_id,
            "camp_id": self.camp_id,
            "allocated_by": self.allocated_by,
            "allocation_date": self.allocation_date,
        }
