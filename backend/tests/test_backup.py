import io
import zipfile


def test_backup_contains_database_and_key(client):
    client.post(
        "/api/applications",
        json={"company": "Acme", "title": "SWE", "status": "applied"},
    )

    r = client.get("/api/backup")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/zip"

    archive = zipfile.ZipFile(io.BytesIO(r.content))
    assert "tracker.db" in archive.namelist()


def test_restore_replaces_current_data(client):
    client.post(
        "/api/applications",
        json={"company": "Original", "title": "SWE", "status": "applied"},
    )
    snapshot = client.get("/api/backup").content

    client.post(
        "/api/applications",
        json={"company": "AddedLater", "title": "PM", "status": "applied"},
    )
    assert len(client.get("/api/applications").json()) == 2

    r = client.post(
        "/api/backup/restore",
        files={"file": ("backup.zip", snapshot, "application/zip")},
    )
    assert r.status_code == 200

    companies = {a["company"] for a in client.get("/api/applications").json()}
    assert companies == {"Original"}


def test_restore_rejects_non_backup_zip(client):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("notes.txt", "hello")

    r = client.post(
        "/api/backup/restore",
        files={"file": ("bad.zip", buffer.getvalue(), "application/zip")},
    )
    assert r.status_code == 400


def test_restore_rejects_garbage(client):
    r = client.post(
        "/api/backup/restore",
        files={"file": ("bad.zip", b"not a zip at all", "application/zip")},
    )
    assert r.status_code == 400


def _stored_password(account_id: int) -> str | None:
    from app.core.security import decrypt
    from app.db import SessionLocal
    from app.models import EmailAccount

    with SessionLocal() as db:
        return decrypt(db.get(EmailAccount, account_id).password_encrypted)


def test_restore_switches_to_the_restored_key(client):
    from cryptography.fernet import Fernet

    from app.config import settings
    from app.core.security import encrypt, reset_cipher

    account_id = client.post(
        "/api/email-accounts",
        json={
            "name": "Work",
            "imap_host": "imap.example.com",
            "username": "me@example.com",
            "password": "hunter2",
        },
    ).json()["id"]
    snapshot = client.get("/api/backup").content

    # Simulate running on a machine with a different key.
    settings.secret_key_file.write_bytes(Fernet.generate_key())
    reset_cipher()
    encrypt("load the other key")  # the app now has the wrong key cached

    r = client.post(
        "/api/backup/restore",
        files={"file": ("backup.zip", snapshot, "application/zip")},
    )
    assert r.status_code == 200
    assert _stored_password(account_id) == "hunter2"


def test_restore_refused_while_sync_running(client):
    from app.services import sync_lock

    client.post("/api/applications", json={"company": "Original", "title": "SWE"})
    snapshot = client.get("/api/backup").content
    client.post("/api/applications", json={"company": "Later", "title": "PM"})

    assert sync_lock.try_acquire()
    try:
        r = client.post(
            "/api/backup/restore",
            files={"file": ("backup.zip", snapshot, "application/zip")},
        )
    finally:
        sync_lock.release()
    assert r.status_code == 409
    assert len(client.get("/api/applications").json()) == 2


def test_failed_copy_puts_previous_data_back(client, monkeypatch):
    from app.api import backup
    from app.config import settings
    from app.services import sync_lock

    client.post("/api/applications", json={"company": "Snapshot", "title": "SWE"})
    snapshot = client.get("/api/backup").content
    client.post("/api/applications", json={"company": "Current", "title": "PM"})
    key_before = settings.secret_key_file.read_bytes()

    def broken_copy(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(backup.shutil, "copy2", broken_copy)
    r = client.post(
        "/api/backup/restore",
        files={"file": ("backup.zip", snapshot, "application/zip")},
    )
    assert r.status_code == 500
    assert "disk full" in r.json()["detail"]
    assert not sync_lock.is_held()

    assert settings.secret_key_file.read_bytes() == key_before
    companies = {a["company"] for a in client.get("/api/applications").json()}
    assert companies == {"Snapshot", "Current"}


# ---------- Scheduled backups ----------
import sqlite3  # noqa: E402

import pytest  # noqa: E402


@pytest.fixture()
def backup_dir(client, tmp_path):
    folder = tmp_path / "backups"
    r = client.put(
        "/api/backup/auto",
        json={"enabled": True, "folder": str(folder), "interval_hours": 6, "keep": 2},
    )
    assert r.status_code == 200, r.text
    yield folder
    client.put("/api/backup/auto", json={"enabled": False})


def _add(client, company):
    client.post(
        "/api/applications",
        json={"company": company, "title": "SWE", "status": "applied"},
    )


def test_auto_backup_settings_validated(client, tmp_path):
    for body in (
        {"folder": "relative/dir"},
        {"folder": ""},
        {"interval_hours": 0},
        {"keep": 0},
        {"keep": 101},
        {"enabled": True, "folder": str(tmp_path / "ok"), "interval_hours": 100000},
    ):
        assert client.put("/api/backup/auto", json=body).status_code == 400, body
    # A rejected update saves nothing.
    assert client.get("/api/backup/auto").json()["interval_hours"] != 100000


def test_backup_now_writes_valid_zip_and_reports_status(client, backup_dir):
    _add(client, "Acme")
    r = client.post("/api/backup/auto/run")
    assert r.status_code == 200
    body = r.json()
    assert body["last_error"] is None and body["last_backup_at"]
    assert len(body["backups"]) == 1

    path = backup_dir / body["backups"][0]["name"]
    with zipfile.ZipFile(path) as archive:
        assert "tracker.db" in archive.namelist()
        archive.extract("tracker.db", backup_dir / "x")
    conn = sqlite3.connect(str(backup_dir / "x" / "tracker.db"))
    try:
        assert conn.execute("SELECT company FROM applications").fetchall() == [("Acme",)]
    finally:
        conn.close()


def test_retention_keeps_newest_n(client, backup_dir):
    for stamp in ("20200101-000001", "20200101-000002", "20200101-000003"):
        (backup_dir / f"apptracker-auto-{stamp}.zip").write_bytes(b"x")
    (backup_dir / "notes.txt").write_text("keep me")
    r = client.post("/api/backup/auto/run")
    names = [b["name"] for b in r.json()["backups"]]
    assert len(names) == 2
    assert "apptracker-auto-20200101-000001.zip" not in names
    assert (backup_dir / "notes.txt").exists()


def test_failed_backup_surfaces_last_error(client, backup_dir, monkeypatch):
    from app.services import auto_backup

    def boom(_dest):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(auto_backup, "snapshot_database", boom)
    assert client.post("/api/backup/auto/run").status_code == 400
    assert "disk I/O error" in client.get("/api/backup/auto").json()["last_error"]


def test_scheduled_job_registered_and_removed(client, backup_dir):
    from app.scheduler import BACKUP_JOB_ID, scheduler

    job = scheduler.get_job(BACKUP_JOB_ID)
    assert job is not None and job.trigger.interval.total_seconds() == 6 * 3600
    client.put("/api/backup/auto", json={"enabled": False})
    assert scheduler.get_job(BACKUP_JOB_ID) is None


def test_restore_listed_backup(client, backup_dir):
    _add(client, "Original")
    name = client.post("/api/backup/auto/run").json()["backups"][0]["name"]
    _add(client, "AddedLater")

    r = client.post("/api/backup/auto/restore", json={"name": name})
    assert r.status_code == 200, r.text
    companies = {a["company"] for a in client.get("/api/applications").json()}
    assert companies == {"Original"}


@pytest.mark.parametrize("name", ["../evil.zip", "tracker.db", "apptracker-auto-1.zip"])
def test_restore_rejects_unlisted_names(client, backup_dir, name):
    r = client.post("/api/backup/auto/restore", json={"name": name})
    assert r.status_code == 400


def _zip_with_db(path, build):
    db = path.with_suffix(".db")
    conn = sqlite3.connect(str(db))
    build(conn)
    conn.commit()
    conn.close()
    with zipfile.ZipFile(path, "w") as archive:
        archive.write(db, "tracker.db")


def test_restore_rejects_newer_schema_and_non_tracker_db(client, backup_dir):
    def newer(conn):
        conn.execute("CREATE TABLE applications (id INTEGER)")
        conn.execute("CREATE TABLE alembic_version (version_num VARCHAR(32))")
        conn.execute("INSERT INTO alembic_version VALUES ('9999_future')")

    def unrelated(conn):
        conn.execute("CREATE TABLE other (id INTEGER)")

    for build, stamp in ((newer, "20200101-000001"), (unrelated, "20200101-000002")):
        _zip_with_db(backup_dir / f"apptracker-auto-{stamp}.zip", build)
        r = client.post(
            "/api/backup/auto/restore",
            json={"name": f"apptracker-auto-{stamp}.zip"},
        )
        assert r.status_code == 400, r.text
    assert "newer version" in client.post(
        "/api/backup/auto/restore",
        json={"name": "apptracker-auto-20200101-000001.zip"},
    ).json()["detail"]
