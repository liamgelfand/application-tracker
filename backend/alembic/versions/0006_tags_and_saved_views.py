"""Tags (many-to-many with applications) and saved list views.

Generated with ``alembic revision --autogenerate``. Like 0004/0005 it skips tables
that already exist, so replaying it over a database that has them is harmless.

Revision ID: 0006_tags_and_saved_views
Revises: 0005_interviews
Create Date: 2026-12-10

"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0006_tags_and_saved_views'
down_revision: str | Sequence[str] | None = '0005_interviews'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if 'saved_views' not in existing:
        _create_saved_views()
    if 'tags' not in existing:
        _create_tags()
    if 'application_tags' not in existing:
        _create_application_tags()


def _create_saved_views() -> None:
    op.create_table('saved_views',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('config', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('name')
    )


def _create_tags() -> None:
    op.create_table('tags',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=50), nullable=False),
    sa.Column('color', sa.String(length=7), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('name')
    )


def _create_application_tags() -> None:
    op.create_table('application_tags',
    sa.Column('application_id', sa.Integer(), nullable=False),
    sa.Column('tag_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['tag_id'], ['tags.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('application_id', 'tag_id')
    )
    with op.batch_alter_table('application_tags', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_application_tags_tag_id'), ['tag_id'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('application_tags', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_application_tags_tag_id'))

    op.drop_table('application_tags')
    op.drop_table('tags')
    op.drop_table('saved_views')
