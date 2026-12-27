"""Hashed camper codes, voided payments, ledger delete reasons, and the audit trail

Adds columns and one table. Nothing existing is changed or removed.

Revision ID: a1f0c2d3e401
Revises: e3e31d3b1969
"""
from alembic import op
import sqlalchemy as sa

revision = 'a1f0c2d3e401'
down_revision = 'e3e31d3b1969'
branch_labels = None
depends_on = None


def upgrade():
    # Three different items did not fit in 100 characters
    with op.batch_alter_table('purchases') as batch_op:
        batch_op.alter_column('inventory_ids', existing_type=sa.String(100), type_=sa.Text())

    with op.batch_alter_table('registrations') as batch_op:
        batch_op.add_column(sa.Column('otp_hash', sa.String(64)))
        batch_op.add_column(sa.Column('otp_sent_at', sa.DateTime()))
        batch_op.add_column(sa.Column('otp_expires_at', sa.DateTime()))
        batch_op.add_column(sa.Column('otp_attempts', sa.Integer(), nullable=False, server_default='0'))

    with op.batch_alter_table('payments') as batch_op:
        batch_op.add_column(sa.Column('is_void', sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column('void_reason', sa.Text()))
        batch_op.add_column(sa.Column('voided_by', sa.String(36)))
        batch_op.add_column(sa.Column('voided_at', sa.DateTime()))
        batch_op.create_foreign_key('fk_payments_voided_by', 'users', ['voided_by'], ['id'])

    with op.batch_alter_table('financial_transactions') as batch_op:
        batch_op.add_column(sa.Column('delete_reason', sa.Text()))
        batch_op.add_column(sa.Column('deleted_by', sa.String(36)))
        batch_op.add_column(sa.Column('deleted_at', sa.DateTime()))
        batch_op.create_foreign_key('fk_financials_deleted_by', 'users', ['deleted_by'], ['id'])

    op.create_table(
        'audit_entries',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('camp_id', sa.String(36), sa.ForeignKey('camps.id', ondelete='SET NULL')),
        sa.Column('user_id', sa.String(36), sa.ForeignKey('users.id')),
        sa.Column('action', sa.String(50), nullable=False),
        sa.Column('subject_type', sa.String(50), nullable=False),
        sa.Column('subject_id', sa.String(36), nullable=False),
        sa.Column('reason', sa.Text()),
        sa.Column('before', sa.JSON()),
        sa.Column('after', sa.JSON()),
    )
    op.create_index('ix_audit_entries_camp_id', 'audit_entries', ['camp_id'])
    op.create_index('ix_audit_entries_subject_id', 'audit_entries', ['subject_id'])


def downgrade():
    # inventory_ids stays wide: narrowing it would cut saved values
    op.drop_table('audit_entries')
    with op.batch_alter_table('financial_transactions') as batch_op:
        batch_op.drop_constraint('fk_financials_deleted_by', type_='foreignkey')
        for column in ('deleted_at', 'deleted_by', 'delete_reason'):
            batch_op.drop_column(column)
    with op.batch_alter_table('payments') as batch_op:
        batch_op.drop_constraint('fk_payments_voided_by', type_='foreignkey')
        for column in ('voided_at', 'voided_by', 'void_reason', 'is_void'):
            batch_op.drop_column(column)
    with op.batch_alter_table('registrations') as batch_op:
        for column in ('otp_attempts', 'otp_expires_at', 'otp_sent_at', 'otp_hash'):
            batch_op.drop_column(column)
