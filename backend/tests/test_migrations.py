"""Alembic migrations: fresh databases, adopting pre-Alembic ones, and drift."""

from __future__ import annotations

import io
import sqlite3
import zipfile
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect

from app import models  # noqa: F401
from app.db import Base, alembic_config, run_migrations

# Schema as created by create_all before job_id, follow_up_dismissed_at,
# suggestions.email_date and dismissed_duplicates existed.
_LEGACY_SCHEMA = """
CREATE TABLE applications (
    id INTEGER NOT NULL PRIMARY KEY,
    company VARCHAR(255) NOT NULL,
    title VARCHAR(255) NOT NULL,
    location VARCHAR(255),
    url VARCHAR(1024),
    source VARCHAR(255),
    salary VARCHAR(255),
    status VARCHAR(32) NOT NULL,
    description TEXT,
    skills TEXT,
    notes TEXT,
    contact_email VARCHAR(255),
    date_applied DATETIME,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL
);
CREATE INDEX ix_applications_company ON applications (company);
CREATE INDEX ix_applications_status ON applications (status);
CREATE TABLE status_events (
    id INTEGER NOT NULL PRIMARY KEY,
    application_id INTEGER NOT NULL,
    from_status VARCHAR(32),
    to_status VARCHAR(32),
    note TEXT,
    source VARCHAR(6) NOT NULL,
    created_at DATETIME NOT NULL,
    FOREIGN KEY(application_id) REFERENCES applications (id) ON DELETE CASCADE
);
CREATE INDEX ix_status_events_application_id ON status_events (application_id);
CREATE TABLE email_accounts (
    id INTEGER NOT NULL PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    imap_host VARCHAR(255) NOT NULL,
    imap_port INTEGER NOT NULL,
    username VARCHAR(255) NOT NULL,
    password_encrypted TEXT,
    use_ssl BOOLEAN NOT NULL,
    folder VARCHAR(255) NOT NULL,
    active BOOLEAN NOT NULL,
    last_synced_at DATETIME,
    last_seen_uid INTEGER,
    created_at DATETIME NOT NULL
);
CREATE TABLE processed_emails (
    id INTEGER NOT NULL PRIMARY KEY,
    account_id INTEGER NOT NULL,
    message_uid VARCHAR(255) NOT NULL,
    message_id VARCHAR(512),
    subject TEXT,
    sender VARCHAR(512),
    received_at DATETIME,
    is_job_related BOOLEAN NOT NULL,
    created_at DATETIME NOT NULL,
    FOREIGN KEY(account_id) REFERENCES email_accounts (id) ON DELETE CASCADE
);
CREATE INDEX ix_processed_emails_account_id ON processed_emails (account_id);
CREATE INDEX ix_processed_emails_message_uid ON processed_emails (message_uid);
CREATE TABLE suggestions (
    id INTEGER NOT NULL PRIMARY KEY,
    application_id INTEGER,
    kind VARCHAR(15) NOT NULL,
    status VARCHAR(8) NOT NULL,
    suggested_status VARCHAR(32),
    summary TEXT,
    payload TEXT,
    confidence INTEGER,
    email_subject TEXT,
    email_sender VARCHAR(512),
    email_snippet TEXT,
    created_at DATETIME NOT NULL,
    FOREIGN KEY(application_id) REFERENCES applications (id) ON DELETE CASCADE
);
CREATE INDEX ix_suggestions_application_id ON suggestions (application_id);
CREATE INDEX ix_suggestions_status ON suggestions (status);
CREATE TABLE llm_providers (
    id INTEGER NOT NULL PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    provider VARCHAR(64) NOT NULL,
    model VARCHAR(255) NOT NULL,
    api_key_encrypted TEXT,
    api_base VARCHAR(512),
    is_active BOOLEAN NOT NULL,
    created_at DATETIME NOT NULL
);
CREATE TABLE settings (
    "key" VARCHAR(255) NOT NULL PRIMARY KEY,
    value TEXT
);
INSERT INTO applications (company, title, status, created_at, updated_at)
VALUES ('LegacyCo', 'SWE', 'applied', '2024-01-01 00:00:00', '2024-01-01 00:00:00');
"""


def _build_legacy_db(path: Path) -> None:
    conn = sqlite3.connect(str(path))
    try:
        conn.executescript(_LEGACY_SCHEMA)
        conn.commit()
    finally:
        conn.close()


def _head() -> str:
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def _current_revision(engine) -> str | None:
    with engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def _schema_drift(engine) -> list:
    with engine.connect() as conn:
        context = MigrationContext.configure(conn, opts={"compare_type": True})
        return compare_metadata(context, Base.metadata)


@pytest.fixture()
def temp_engine(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'tracker.db'}")
    yield engine
    engine.dispose()


def test_fresh_database_is_created_at_head(temp_engine):
    run_migrations(temp_engine)

    tables = set(inspect(temp_engine).get_table_names())
    assert set(Base.metadata.tables) <= tables
    assert _current_revision(temp_engine) == _head()


def test_migrations_match_models(temp_engine):
    """Schema drift: models changed without a matching revision.

    Fix with `alembic revision --autogenerate -m "..."` (see CONTRIBUTING.md).
    """
    run_migrations(temp_engine)
    assert _schema_drift(temp_engine) == []


def test_legacy_database_is_adopted(tmp_path, temp_engine):
    _build_legacy_db(tmp_path / "tracker.db")

    run_migrations(temp_engine)

    inspector = inspect(temp_engine)
    app_cols = {c["name"] for c in inspector.get_columns("applications")}
    assert {"job_id", "follow_up_dismissed_at"} <= app_cols
    assert "email_date" in {c["name"] for c in inspector.get_columns("suggestions")}
    assert "dismissed_duplicates" in inspector.get_table_names()
    assert "ix_applications_job_id" in {
        i["name"] for i in inspector.get_indexes("applications")
    }
    assert _current_revision(temp_engine) == _head()
    assert _schema_drift(temp_engine) == []

    with temp_engine.connect() as conn:
        rows = conn.exec_driver_sql("SELECT company FROM applications").fetchall()
    assert [r[0] for r in rows] == ["LegacyCo"]


def test_upgrade_from_0002_adds_oauth_columns_with_defaults(temp_engine):
    from alembic import command

    config = alembic_config()
    with temp_engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0002_email_account_uid_validity")
    with temp_engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO email_accounts (name, imap_host, imap_port, username, "
            "password_encrypted, use_ssl, folder, active, created_at) VALUES "
            "('Old', 'imap.example.com', 993, 'me', 'enc', 1, 'INBOX', 1, "
            "'2026-01-01 00:00:00')"
        )

    run_migrations(temp_engine)

    cols = {c["name"] for c in inspect(temp_engine).get_columns("email_accounts")}
    assert {
        "auth_type",
        "oauth_client_id",
        "oauth_client_secret_encrypted",
        "oauth_refresh_token_encrypted",
        "oauth_access_token_encrypted",
        "oauth_expires_at",
        "instant_sync",
    } <= cols
    with temp_engine.connect() as conn:
        row = conn.exec_driver_sql(
            "SELECT auth_type, instant_sync, password_encrypted FROM email_accounts"
        ).one()
    assert tuple(row) == ("password", 0, "enc")
    assert _current_revision(temp_engine) == _head()
    assert _schema_drift(temp_engine) == []


def test_migrations_are_idempotent(temp_engine):
    run_migrations(temp_engine)
    run_migrations(temp_engine)
    assert _current_revision(temp_engine) == _head()


def test_restoring_pre_alembic_backup_upgrades_it(client, tmp_path):
    legacy = tmp_path / "tracker.db"
    _build_legacy_db(legacy)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.write(legacy, "tracker.db")

    r = client.post(
        "/api/backup/restore",
        files={"file": ("old.zip", buffer.getvalue(), "application/zip")},
    )
    assert r.status_code == 200

    from app.db import engine

    assert _current_revision(engine) == _head()
    assert _schema_drift(engine) == []
    apps = client.get("/api/applications").json()
    assert [a["company"] for a in apps] == ["LegacyCo"]


def test_upgrade_from_0003_adds_contact_tables(temp_engine):
    from alembic import command

    config = alembic_config()
    with temp_engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0003_email_account_oauth")
    assert "contacts" not in inspect(temp_engine).get_table_names()

    run_migrations(temp_engine)

    inspector = inspect(temp_engine)
    assert {"contacts", "application_contacts"} <= set(inspector.get_table_names())
    assert _current_revision(temp_engine) == _head()
    assert _schema_drift(temp_engine) == []


def test_upgrade_from_0004_adds_interviews_table(temp_engine):
    from alembic import command

    config = alembic_config()
    with temp_engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0004_contacts")
    assert "interviews" not in inspect(temp_engine).get_table_names()

    run_migrations(temp_engine)

    inspector = inspect(temp_engine)
    columns = {c["name"] for c in inspector.get_columns("interviews")}
    assert {"application_id", "scheduled_at", "timezone", "duration_minutes", "kind"} <= columns
    assert _current_revision(temp_engine) == _head()
    assert _schema_drift(temp_engine) == []
