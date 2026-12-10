"""OAuth2 sign-in (Gmail / Microsoft 365) and instant sync per email account.

Idempotent like 0002: only adds the columns that are missing.

Revision ID: 0003_email_account_oauth
Revises: 0002_email_account_uid_validity
Create Date: 2026-12-09
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_email_account_oauth"
down_revision: str | Sequence[str] | None = "0002_email_account_uid_validity"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _new_columns() -> list[sa.Column]:
    return [
        sa.Column(
            "auth_type", sa.String(length=32), nullable=False, server_default="password"
        ),
        sa.Column("oauth_client_id", sa.String(length=512), nullable=True),
        sa.Column("oauth_client_secret_encrypted", sa.Text(), nullable=True),
        sa.Column("oauth_refresh_token_encrypted", sa.Text(), nullable=True),
        sa.Column("oauth_access_token_encrypted", sa.Text(), nullable=True),
        sa.Column("oauth_expires_at", sa.DateTime(), nullable=True),
        sa.Column(
            "instant_sync", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    ]


def upgrade() -> None:
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("email_accounts")}
    missing = [c for c in _new_columns() if c.name not in existing]
    if missing:
        with op.batch_alter_table("email_accounts") as batch:
            for column in missing:
                batch.add_column(column)


def downgrade() -> None:
    with op.batch_alter_table("email_accounts") as batch:
        for column in reversed(_new_columns()):
            batch.drop_column(column.name)
