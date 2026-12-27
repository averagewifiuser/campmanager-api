from app.extensions import db
from app._shared.models import BaseModel
from app.extensions import bcrypt
from app._shared.one_time_code import HasOneTimeCode


class User(HasOneTimeCode, BaseModel):
    """Someone on a team. They sign in with a code, or with a password if they set one."""
    __tablename__ = 'users'
    
    email = db.Column(db.String(255), unique=True)
    phone = db.Column(db.String(20), unique=True)
    password_hash = db.Column(db.String(255))
    full_name = db.Column(db.String(255), nullable=False)
    last_sign_in_at = db.Column(db.DateTime)
    # Tokens issued before this moment no longer work
    sessions_valid_from = db.Column(db.DateTime)
    # No longer read: memberships and camp jobs decide access. Kept so an older release can still run.
    role = db.Column(db.Enum('camp_manager', 'volunteer', name='user_roles'), 
                    default='camp_manager', nullable=False)
    permissions = db.Column(db.JSON, 
                            default=[], nullable=False)
    
    # Relationships
    # expenses = db.relationship('Expense', backref='manager', lazy=True)
    registration_links = db.relationship('RegistrationLink', backref='manager', lazy=True)
    
    def set_password(self, password):
        """Hash and set password"""
        self.password_hash = bcrypt.generate_password_hash(password).decode("utf-8")
    
    def check_password(self, password):
        """Check if provided password matches hash"""
        return bool(self.password_hash) and bcrypt.check_password_hash(self.password_hash, password)
    
    def to_dict(self, for_api=False):
        """Who they are. Never the password or code hashes."""
        return {
            'id': self.id,
            'full_name': self.full_name,
            'email': self.email,
            'phone': self.phone,
        }

    def __repr__(self):
        return f"User(id={self.id}, email={self.email}, full_name={self.full_name}, role={self.role})"
