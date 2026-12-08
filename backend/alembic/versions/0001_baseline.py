"""Baseline: the full schema as of adopting Alembic.

Databases created before Alembic were built with ``create_all`` plus ad-hoc
``ALTER TABLE ADD COLUMN`` calls, so an existing file may be missing columns
added later (``applications.job_id``, ``applications.follow_up_dismissed_at``,
``suggestions.email_date``), their indexes, or whole tables such as
``dismissed_duplicates``. This revision is therefore idempotent: it creates
whatever is missing and leaves everything else alone, so it serves both a
fresh database and adopting a pre-Alembic one (app/db.py: run_migrations).

The schema is spelled out here rather than taken from app.models, so later
model changes never alter what this revision does.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-08
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001_baseline"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_APPLICATION_STATUSES = (
    "saved",
    "applied",
    "online_assessment",
    "phone_screen",
    "interview",
    "offer",
    "rejected",
    "ghosted",
    "accepted",
)


def _application_status() -> sa.Enum:
    return sa.Enum(
        *_APPLICATION_STATUSES,
        name="applicationstatus",
        native_enum=False,
        length=32,
    )


def _baseline_metadata() -> sa.MetaData:
    metadata = sa.MetaData()
    sa.Table(
        "applications",
        metadata,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("company", sa.String(length=255), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("location", sa.String(length=255), nullable=True),
        sa.Column("url", sa.String(length=1024), nullable=True),
        sa.Column("source", sa.String(length=255), nullable=True),
        sa.Column("salary", sa.String(length=255), nullable=True),
        sa.Column("status", _application_status(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("skills", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("contact_email", sa.String(length=255), nullable=True),
        sa.Column("job_id", sa.String(length=128), nullable=True),
        sa.Column("date_applied", sa.DateTime(), nullable=True),
        sa.Column("follow_up_dismissed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.Index("ix_applications_company", "company"),
        sa.Index("ix_applications_job_id", "job_id"),
        sa.Index("ix_applications_status", "status"),
    )
    sa.Table(
        "email_accounts",
        metadata,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("imap_host", sa.String(length=255), nullable=False),
        sa.Column("imap_port", sa.Integer(), nullable=False),
        sa.Column("username", sa.String(length=255), nullable=False),
        sa.Column("password_encrypted", sa.Text(), nullable=True),
        sa.Column("use_ssl", sa.Boolean(), nullable=False),
        sa.Column("folder", sa.String(length=255), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("last_synced_at", sa.DateTime(), nullable=True),
        sa.Column("last_seen_uid", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    sa.Table(
        "llm_providers",
        metadata,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=255), nullable=False),
        sa.Column("api_key_encrypted", sa.Text(), nullable=True),
        sa.Column("api_base", sa.String(length=512), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    sa.Table(
        "settings",
        metadata,
        sa.Column("key", sa.String(length=255), nullable=False),
        sa.Column("value", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("key"),
    )
    sa.Table(
        "dismissed_duplicates",
        metadata,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("low_id", sa.Integer(), nullable=False),
        sa.Column("high_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["high_id"], ["applications.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["low_id"], ["applications.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("low_id", "high_id", name="uq_dismissed_pair"),
        sa.Index("ix_dismissed_duplicates_high_id", "high_id"),
        sa.Index("ix_dismissed_duplicates_low_id", "low_id"),
    )
    sa.Table(
        "processed_emails",
        metadata,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("message_uid", sa.String(length=255), nullable=False),
        sa.Column("message_id", sa.String(length=512), nullable=True),
        sa.Column("subject", sa.Text(), nullable=True),
        sa.Column("sender", sa.String(length=512), nullable=True),
        sa.Column("received_at", sa.DateTime(), nullable=True),
        sa.Column("is_job_related", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["account_id"], ["email_accounts.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.Index("ix_processed_emails_account_id", "account_id"),
        sa.Index("ix_processed_emails_message_uid", "message_uid"),
    )
    sa.Table(
        "status_events",
        metadata,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("application_id", sa.Integer(), nullable=False),
        sa.Column("from_status", _application_status(), nullable=True),
        sa.Column("to_status", _application_status(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "source",
            sa.Enum("manual", "email", "system", name="eventsource"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["application_id"], ["applications.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.Index("ix_status_events_application_id", "application_id"),
    )
    sa.Table(
        "suggestions",
        metadata,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("application_id", sa.Integer(), nullable=True),
        sa.Column(
            "kind",
            sa.Enum("status_change", "new_application", "note", name="suggestionkind"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum("pending", "approved", "rejected", name="suggestionstatus"),
            nullable=False,
        ),
        sa.Column("suggested_status", _application_status(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("payload", sa.Text(), nullable=True),
        sa.Column("confidence", sa.Integer(), nullable=True),
        sa.Column("email_subject", sa.Text(), nullable=True),
        sa.Column("email_sender", sa.String(length=512), nullable=True),
        sa.Column("email_snippet", sa.Text(), nullable=True),
        sa.Column("email_date", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["application_id"], ["applications.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.Index("ix_suggestions_application_id", "application_id"),
        sa.Index("ix_suggestions_status", "status"),
    )
    return metadata


def upgrade() -> None:
    bind = op.get_bind()
    metadata = _baseline_metadata()
    existing_tables = set(sa.inspect(bind).get_table_names())

    missing = [t for t in metadata.sorted_tables if t.name not in existing_tables]
    metadata.create_all(bind, tables=missing)

    for table in metadata.sorted_tables:
        if table.name not in existing_tables:
            continue
        inspector = sa.inspect(bind)
        columns = {c["name"] for c in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in columns:
                continue
            # SQLite can only ADD a NOT NULL column with a default; every
            # column added after the original release was nullable anyway.
            op.add_column(
                table.name, sa.Column(column.name, column.type, nullable=True)
            )
        indexes = {i["name"] for i in inspector.get_indexes(table.name)}
        for index in table.indexes:
            if index.name not in indexes:
                op.create_index(
                    index.name,
                    table.name,
                    [c.name for c in index.columns],
                    unique=bool(index.unique),
                )


def downgrade() -> None:
    _baseline_metadata().drop_all(op.get_bind())
