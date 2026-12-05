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
