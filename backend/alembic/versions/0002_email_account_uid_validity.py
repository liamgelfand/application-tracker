"""Track IMAP UIDVALIDITY per email account.

Idempotent: a pre-Alembic database may already have the column from the old
ad-hoc migration.

Revision ID: 0002_email_account_uid_validity
Revises: 0001_baseline
Create Date: 2026-12-09
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_email_account_uid_validity"
down_revision: str | Sequence[str] | None = "0001_baseline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("email_accounts")}
    if "uid_validity" not in columns:
        with op.batch_alter_table("email_accounts") as batch:
            batch.add_column(sa.Column("uid_validity", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("email_accounts") as batch:
        batch.drop_column("uid_validity")
