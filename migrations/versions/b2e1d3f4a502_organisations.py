"""Organisations, memberships, jobs per camp, shared churches and sign-in by code

Everything that exists moves into one organisation. Churches with the same name and place are
joined: campers point at one of them, and previous_church_id keeps what they pointed at before.
No row is deleted and no money is touched.

Revision ID: b2e1d3f4a502
Revises: a1f0c2d3e401
"""
import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = 'b2e1d3f4a502'
down_revision = 'a1f0c2d3e401'
branch_labels = None
depends_on = None

FIRST_NAME = 'My organisation'


def upgrade():
    create_tables()
    add_columns()
    move_into_one_organisation(op.get_bind())
    with op.batch_alter_table('camps') as batch_op:
        batch_op.alter_column('organisation_id', existing_type=sa.String(36), nullable=False)
        batch_op.create_index('ix_camps_organisation_id', ['organisation_id'])
    with op.batch_alter_table('churches') as batch_op:
        batch_op.alter_column('organisation_id', existing_type=sa.String(36), nullable=False)
        batch_op.create_index('ix_churches_organisation_id', ['organisation_id'])


def create_tables():
    op.create_table(
        'organisations',
        *base_columns(),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('colour', sa.String(7), nullable=False, server_default='#1F4E8C'),
        sa.Column('logo', sa.LargeBinary()),
        sa.Column('logo_type', sa.String(20)),
        sa.Column('sms_sender', sa.String(11), nullable=False, server_default='NBC2025'),
        sa.Column('reply_to_email', sa.String(255)),
    )
    op.create_table(
        'memberships',
        *base_columns(),
        sa.Column('user_id', sa.String(36), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('organisation_id', sa.String(36), sa.ForeignKey('organisations.id'), nullable=False),
        sa.Column('role', sa.String(20), nullable=False),
        sa.UniqueConstraint('user_id', 'organisation_id', name='one_membership_per_person'),
    )
    op.create_index('ix_memberships_organisation_id', 'memberships', ['organisation_id'])


def base_columns():
    return (
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
    )


def add_columns():
    with op.batch_alter_table('users') as batch_op:
        batch_op.alter_column('email', existing_type=sa.String(255), nullable=True)
        batch_op.alter_column('password_hash', existing_type=sa.String(255), nullable=True)
        batch_op.add_column(sa.Column('phone', sa.String(20)))
        batch_op.add_column(sa.Column('last_sign_in_at', sa.DateTime()))
        batch_op.add_column(sa.Column('sessions_valid_from', sa.DateTime()))
        batch_op.add_column(sa.Column('otp_hash', sa.String(64)))
        batch_op.add_column(sa.Column('otp_sent_at', sa.DateTime()))
        batch_op.add_column(sa.Column('otp_expires_at', sa.DateTime()))
        batch_op.add_column(sa.Column('otp_attempts', sa.Integer(), nullable=False, server_default='0'))
        batch_op.create_unique_constraint('users_phone_unique', ['phone'])
    with op.batch_alter_table('camp_workers') as batch_op:
        batch_op.add_column(sa.Column('job', sa.String(20)))
        batch_op.add_column(sa.Column('permissions', sa.JSON()))
        batch_op.add_column(sa.Column('access_ends', sa.Date()))
    with op.batch_alter_table('camps') as batch_op:
        batch_op.add_column(sa.Column('organisation_id', sa.String(36)))
        batch_op.create_foreign_key('fk_camps_organisation', 'organisations', ['organisation_id'], ['id'])
    with op.batch_alter_table('churches') as batch_op:
        batch_op.alter_column('camp_id', existing_type=sa.String(36), nullable=True)
        batch_op.add_column(sa.Column('organisation_id', sa.String(36)))
        batch_op.add_column(sa.Column('merged_into_id', sa.String(36)))
        batch_op.create_foreign_key('fk_churches_organisation', 'organisations', ['organisation_id'], ['id'])
        batch_op.create_foreign_key('fk_churches_merged_into', 'churches', ['merged_into_id'], ['id'])
    with op.batch_alter_table('registrations') as batch_op:
        batch_op.add_column(sa.Column('previous_church_id', sa.String(36)))
        batch_op.create_foreign_key('fk_registrations_previous_church', 'churches', ['previous_church_id'], ['id'])
    with op.batch_alter_table('audit_entries') as batch_op:
        batch_op.add_column(sa.Column('organisation_id', sa.String(36)))
        batch_op.create_foreign_key('fk_audit_entries_organisation', 'organisations', ['organisation_id'], ['id'])


def move_into_one_organisation(bind):
    if not bind.execute(sa.text(
        'SELECT 1 WHERE EXISTS (SELECT 1 FROM camps) OR EXISTS (SELECT 1 FROM camp_workers)'
    )).first():
        return
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    organisation_id = str(uuid.uuid4())
    bind.execute(sa.text(
        'INSERT INTO organisations (id, created_at, updated_at, name) VALUES (:id, :now, :now, :name)'
    ), {'id': organisation_id, 'now': now, 'name': FIRST_NAME})
    for table in ('camps', 'churches'):
        bind.execute(sa.text(f'UPDATE {table} SET organisation_id = :id'), {'id': organisation_id})
    add_memberships(bind, organisation_id, now)
    bind.execute(sa.text(
        'UPDATE camp_workers SET permissions = '
        '(SELECT users.permissions FROM users WHERE users.id = camp_workers.user_id)'
    ))
    join_same_churches(bind)


def add_memberships(bind, organisation_id, now):
    """Camp managers become managers. Accounts that belong to no camp get nothing."""
    people = bind.execute(sa.text(
        'SELECT id, role FROM users WHERE id IN (SELECT user_id FROM camp_workers)'
    )).all()
    for user_id, role in people:
        bind.execute(sa.text(
            'INSERT INTO memberships (id, created_at, updated_at, user_id, organisation_id, role) '
            'VALUES (:id, :now, :now, :user_id, :organisation_id, :role)'
        ), {
            'id': str(uuid.uuid4()), 'now': now, 'user_id': user_id, 'organisation_id': organisation_id,
            'role': 'manager' if role == 'camp_manager' else 'volunteer',
        })


def join_same_churches(bind):
    """Only an exact match on name, district, area and region counts as the same church."""
    kept = {}
    churches = bind.execute(sa.text(
        'SELECT id, name, district, area, region FROM churches ORDER BY created_at, id'
    )).all()
    for church_id, *place in churches:
        key = tuple((text or '').strip().lower() for text in place)
        original = kept.setdefault(key, church_id)
        if original == church_id:
            continue
        ids = {'kept': original, 'copy': church_id}
        bind.execute(sa.text('UPDATE churches SET merged_into_id = :kept WHERE id = :copy'), ids)
        bind.execute(sa.text(
            'UPDATE registrations SET previous_church_id = church_id, church_id = :kept WHERE church_id = :copy'
        ), ids)


def downgrade():
    bind = op.get_bind()
    bind.execute(sa.text(
        'UPDATE registrations SET church_id = previous_church_id WHERE previous_church_id IS NOT NULL'
    ))
    with op.batch_alter_table('audit_entries') as batch_op:
        batch_op.drop_constraint('fk_audit_entries_organisation', type_='foreignkey')
        batch_op.drop_column('organisation_id')
    with op.batch_alter_table('registrations') as batch_op:
        batch_op.drop_constraint('fk_registrations_previous_church', type_='foreignkey')
        batch_op.drop_column('previous_church_id')
    # churches.camp_id, users.email and users.password_hash stay optional: newer rows may not have them
    with op.batch_alter_table('churches') as batch_op:
        batch_op.drop_index('ix_churches_organisation_id')
        batch_op.drop_constraint('fk_churches_merged_into', type_='foreignkey')
        batch_op.drop_constraint('fk_churches_organisation', type_='foreignkey')
        batch_op.drop_column('merged_into_id')
        batch_op.drop_column('organisation_id')
    with op.batch_alter_table('camps') as batch_op:
        batch_op.drop_index('ix_camps_organisation_id')
        batch_op.drop_constraint('fk_camps_organisation', type_='foreignkey')
        batch_op.drop_column('organisation_id')
    with op.batch_alter_table('camp_workers') as batch_op:
        for column in ('access_ends', 'permissions', 'job'):
            batch_op.drop_column(column)
    with op.batch_alter_table('users') as batch_op:
        batch_op.drop_constraint('users_phone_unique', type_='unique')
        for column in ('otp_attempts', 'otp_expires_at', 'otp_sent_at', 'otp_hash',
                       'sessions_valid_from', 'last_sign_in_at', 'phone'):
            batch_op.drop_column(column)
    op.drop_table('memberships')
    op.drop_table('organisations')
