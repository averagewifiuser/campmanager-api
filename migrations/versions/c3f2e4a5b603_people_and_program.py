"""Registration status, groups, waitlist, link options, desk settings and the program

Only adds columns and tables. Everyone already registered stays registered.

Revision ID: c3f2e4a5b603
Revises: b2e1d3f4a502
"""
import sqlalchemy as sa
from alembic import op

revision = 'c3f2e4a5b603'
down_revision = 'b2e1d3f4a502'
branch_labels = None
depends_on = None


def record_columns():
    return (
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('camp_id', sa.String(36), sa.ForeignKey('camps.id'), nullable=False, index=True),
    )


def upgrade():
    op.create_table(
        'registration_groups', *record_columns(),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('payer_name', sa.String(255), nullable=False),
        sa.Column('payer_phone', sa.String(20), nullable=False),
    )
    op.create_table(
        'waitlist_entries', *record_columns(),
        sa.Column('link_id', sa.String(36), sa.ForeignKey('registration_links.id')),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('phone', sa.String(20), nullable=False),
        sa.Column('status', sa.String(20), nullable=False),
        sa.Column('offer_token', sa.String(64), unique=True),
        sa.Column('offer_expires_at', sa.DateTime()),
    )
    op.create_table(
        'program_sessions', *record_columns(),
        sa.Column('title', sa.String(255), nullable=False),
        sa.Column('venue', sa.String(255)),
        sa.Column('kind', sa.String(20), nullable=False),
        sa.Column('audience', sa.String(255)),
        sa.Column('notes', sa.Text()),
        sa.Column('starts_at', sa.DateTime(), nullable=False),
        sa.Column('ends_at', sa.DateTime(), nullable=False),
    )
    with op.batch_alter_table('registrations') as batch_op:
        batch_op.add_column(sa.Column('status', sa.String(20), nullable=False, server_default='registered'))
        batch_op.add_column(sa.Column('group_id', sa.String(36)))
        batch_op.add_column(sa.Column('checked_in_at', sa.DateTime()))
        batch_op.add_column(sa.Column('checked_in_by', sa.String(36)))
        batch_op.create_foreign_key('fk_registrations_group', 'registration_groups', ['group_id'], ['id'])
        batch_op.create_foreign_key('fk_registrations_checked_in_by', 'users', ['checked_in_by'], ['id'])
    with op.batch_alter_table('registration_links') as batch_op:
        batch_op.add_column(sa.Column('requires_approval', sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column('fee', sa.Numeric(10, 2)))
        batch_op.add_column(sa.Column('question_ids', sa.JSON()))
    with op.batch_alter_table('camps') as batch_op:
        batch_op.add_column(sa.Column('allow_unpaid_checkin', sa.Boolean(), nullable=False, server_default=sa.true()))
        batch_op.add_column(sa.Column('plates_per_camper', sa.Integer(), nullable=False, server_default='1'))

    # The old rule also allowed only one past room, so giving up a second room failed
    with op.batch_alter_table('room_allocations') as batch_op:
        batch_op.drop_constraint('uq_registration_camp_allocation', type_='unique')
    op.create_index('uq_one_active_room', 'room_allocations', ['registration_id'], unique=True,
                    postgresql_where=sa.text('is_active'), sqlite_where=sa.text('is_active'))


def downgrade():
    op.drop_index('uq_one_active_room', 'room_allocations')
    with op.batch_alter_table('room_allocations') as batch_op:
        batch_op.create_unique_constraint(
            'uq_registration_camp_allocation', ['registration_id', 'camp_id', 'is_active'])
    with op.batch_alter_table('camps') as batch_op:
        batch_op.drop_column('plates_per_camper')
        batch_op.drop_column('allow_unpaid_checkin')
    with op.batch_alter_table('registration_links') as batch_op:
        for column in ('question_ids', 'fee', 'requires_approval'):
            batch_op.drop_column(column)
    with op.batch_alter_table('registrations') as batch_op:
        batch_op.drop_constraint('fk_registrations_checked_in_by', type_='foreignkey')
        batch_op.drop_constraint('fk_registrations_group', type_='foreignkey')
        for column in ('checked_in_by', 'checked_in_at', 'group_id', 'status'):
            batch_op.drop_column(column)
    for table in ('program_sessions', 'waitlist_entries', 'registration_groups'):
        op.drop_table(table)
