"""Job offers, for side-by-side comparison.

Like 0004-0006 it skips a table that already exists, so replaying it over a
database that has it is harmless.

Revision ID: 0007_offers
Revises: 0006_tags_and_saved_views
Create Date: 2026-12-10

"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0007_offers'
down_revision: str | Sequence[str] | None = '0006_tags_and_saved_views'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if 'offers' in set(sa.inspect(op.get_bind()).get_table_names()):
        return
    op.create_table('offers',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('application_id', sa.Integer(), nullable=False),
    sa.Column('base_salary', sa.Integer(), server_default='0', nullable=False),
    sa.Column('bonus', sa.Integer(), server_default='0', nullable=False),
    sa.Column('equity', sa.Integer(), server_default='0', nullable=False),
    sa.Column('equity_vest_years', sa.Integer(), server_default='4', nullable=False),
    sa.Column('sign_on', sa.Integer(), server_default='0', nullable=False),
    sa.Column('pto_days', sa.Integer(), nullable=True),
    sa.Column('benefits_notes', sa.Text(), nullable=True),
    sa.Column('location', sa.String(length=255), nullable=True),
    sa.Column('work_mode', sa.String(length=16), nullable=True),
    sa.Column('start_date', sa.Date(), nullable=True),
    sa.Column('deadline', sa.Date(), nullable=True),
    sa.Column('status', sa.String(length=16), server_default='pending', nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('offers', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_offers_application_id'), ['application_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_offers_deadline'), ['deadline'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('offers', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_offers_deadline'))
        batch_op.drop_index(batch_op.f('ix_offers_application_id'))

    op.drop_table('offers')
