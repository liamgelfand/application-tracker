"""Inbox sync: locking, background runs, reset ordering and IMAP UID handling."""

from __future__ import annotations

import threading
import time
from email.message import EmailMessage

import pytest


def _create_account(client, **overrides) -> int:
    body = {
        "name": "Work",
        "imap_host": "imap.example.com",
        "username": "me@example.com",
        "password": "app-password",
    }
    body.update(overrides)
    r = client.post("/api/email-accounts", json=body)
    assert r.status_code == 201
    return r.json()["id"]


def _wait_for_unlock(timeout: float = 5.0) -> None:
    from app.services import sync_lock

    deadline = time.monotonic() + timeout
    while sync_lock.is_held():
        assert time.monotonic() < deadline, "background sync never released the lock"
        time.sleep(0.01)


@pytest.fixture()
def blocking_sync(monkeypatch):
    """Replace the real sync with one that waits until the test lets it finish."""
    from app.api import emails

    started = threading.Event()
    finish = threading.Event()
    calls: list[tuple[int, int]] = []

    def fake_sync(db, account, *, fetch_limit=25):
        calls.append((account.id, fetch_limit))
        started.set()
        finish.wait(5)
        return {}

    monkeypatch.setattr(emails, "sync_account", fake_sync)
    yield started, finish, calls
    finish.set()
    _wait_for_unlock()


# ---------- reset ----------


def test_reset_orders_uids_numerically(client):
    from app.db import SessionLocal
    from app.models import EmailAccount, ProcessedEmail

    account_id = _create_account(client)
    uids = ["5", "99"] + [str(u) for u in range(100, 109)]  # 11 markers
    with SessionLocal() as db:
        for uid in uids:
            db.add(ProcessedEmail(account_id=account_id, message_uid=uid))
        db.get(EmailAccount, account_id).last_seen_uid = 108
        db.commit()

    r = client.post(f"/api/email-accounts/{account_id}/reset")
    assert r.status_code == 200
    assert "Reset 10" in r.json()["message"]

    with SessionLocal() as db:
        left = [p.message_uid for p in db.query(ProcessedEmail).all()]
        assert left == ["5"]
        assert db.get(EmailAccount, account_id).last_seen_uid == 98


def test_reset_ignores_markers_retired_by_uidvalidity_change(client):
    from app.db import SessionLocal
    from app.models import EmailAccount, ProcessedEmail

    account_id = _create_account(client)
    with SessionLocal() as db:
        for uid in ("1700000000:41", "1700000000:42", "7", "8"):
            db.add(ProcessedEmail(account_id=account_id, message_uid=uid))
        db.get(EmailAccount, account_id).last_seen_uid = 8
        db.commit()

    r = client.post(f"/api/email-accounts/{account_id}/reset")
    assert "Reset 2" in r.json()["message"]
    with SessionLocal() as db:
        left = sorted(p.message_uid for p in db.query(ProcessedEmail).all())
        assert left == ["1700000000:41", "1700000000:42"]
        assert db.get(EmailAccount, account_id).last_seen_uid == 6


def test_reset_refused_while_sync_running(client, blocking_sync):
    from app.db import SessionLocal
    from app.models import EmailAccount, ProcessedEmail

    started, finish, _ = blocking_sync
    account_id = _create_account(client)
    with SessionLocal() as db:
        db.add(ProcessedEmail(account_id=account_id, message_uid="9"))
        db.get(EmailAccount, account_id).last_seen_uid = 9
        db.commit()

    assert client.post(f"/api/email-accounts/{account_id}/sync").status_code == 200
    assert started.wait(5)
    assert client.post(f"/api/email-accounts/{account_id}/reset").status_code == 409
    finish.set()
    _wait_for_unlock()
    with SessionLocal() as db:
        assert db.query(ProcessedEmail).count() == 1  # untouched


def test_reset_with_sync_starts_sync_under_the_same_lock(client, blocking_sync):
    from app.db import SessionLocal
    from app.models import EmailAccount, ProcessedEmail

    started, finish, calls = blocking_sync
    account_id = _create_account(client)
    with SessionLocal() as db:
        db.add(ProcessedEmail(account_id=account_id, message_uid="9"))
        db.get(EmailAccount, account_id).last_seen_uid = 9
        db.commit()

    r = client.post(f"/api/email-accounts/{account_id}/reset?sync=true")
    assert r.status_code == 200
    assert "Sync started" in r.json()["message"]
    assert started.wait(5)
    assert client.post(f"/api/email-accounts/{account_id}/sync").status_code == 409
    finish.set()
    _wait_for_unlock()
    assert calls == [(account_id, 25)]
    with SessionLocal() as db:
        assert db.query(ProcessedEmail).count() == 0
        assert db.get(EmailAccount, account_id).last_seen_uid == 8


# ---------- locking + background sync ----------


def test_sync_now_runs_in_background_and_blocks_overlaps(
    client, blocking_sync, monkeypatch
):
    from app.services.email import poller

    started, finish, calls = blocking_sync
    account_id = _create_account(client)

    r = client.post(f"/api/email-accounts/{account_id}/sync")
    assert r.status_code == 200
    assert r.json()["started"] is True
    assert started.wait(5)

    # Everything else that syncs or swaps the database is refused meanwhile.
    assert client.post(f"/api/email-accounts/{account_id}/sync").status_code == 409
    assert client.post("/api/email-accounts/sync-all").status_code == 409
    restore = client.post(
        "/api/backup/restore",
        files={"file": ("b.zip", client.get("/api/backup").content, "application/zip")},
    )
    assert restore.status_code == 409

    scheduled: list[bool] = []
    monkeypatch.setattr(poller, "sync_active_accounts", lambda: scheduled.append(True))
    poller.sync_all_accounts()  # scheduler entry point
    assert scheduled == []

    finish.set()
    _wait_for_unlock()
    assert calls == [(account_id, 25)]
    # Free again once the first sync is done.
    assert client.post(f"/api/email-accounts/{account_id}/sync").status_code == 200


def test_catch_up_rolls_back_cursor_and_runs_in_background(client, blocking_sync):
    from app.db import SessionLocal
    from app.models import EmailAccount

    started, finish, calls = blocking_sync
    account_id = _create_account(client)
    with SessionLocal() as db:
        db.get(EmailAccount, account_id).last_seen_uid = 500
        db.commit()

    r = client.post(f"/api/email-accounts/{account_id}/catch-up?lookback=50")
    assert r.status_code == 200
    assert r.json()["started"] is True
    assert "rolled back from 500 by 50" in r.json()["message"]
    assert started.wait(5)
    assert client.post(f"/api/email-accounts/{account_id}/catch-up").status_code == 409

    finish.set()
    _wait_for_unlock()
    assert calls == [(account_id, 50)]
    with SessionLocal() as db:
        assert db.get(EmailAccount, account_id).last_seen_uid == 450


def test_catch_up_before_first_sync_does_not_start(client, blocking_sync):
    _, _, calls = blocking_sync
    account_id = _create_account(client)
    r = client.post(f"/api/email-accounts/{account_id}/catch-up")
    assert r.status_code == 200
    assert r.json()["started"] is False
    assert calls == []


def test_failed_background_sync_releases_lock_and_reports(client, monkeypatch):
    from app.api import emails
    from app.services import sync_progress

    def boom(db, account, *, fetch_limit=25):
        raise RuntimeError("imap down")

    monkeypatch.setattr(emails, "sync_account", boom)
    account_id = _create_account(client)
    assert client.post(f"/api/email-accounts/{account_id}/sync").status_code == 200
    _wait_for_unlock()
    state = sync_progress.get()
    assert state["phase"] == "error"
    assert "imap down" in state["message"]


def test_progress_counts_finished_syncs_even_between_polls(client):
    """The UI reloads on this counter, so a sync too fast to be seen
    `running` must still bump it."""
    from app.services import sync_progress

    def finished():
        return client.get("/api/email-accounts/sync-progress").json()["finished"]

    before = finished()
    sync_progress.begin(1, "Inbox")
    sync_progress.finish("Done")
    assert finished() == before + 1

    sync_progress.begin(1, "Inbox")
    sync_progress.fail("boom")
    sync_progress.release()  # already stopped: must not count twice
    assert finished() == before + 2

    sync_progress.begin(1, "Inbox")
    sync_progress.release()  # crashed sync cleared by release
    assert finished() == before + 3


def test_scheduler_runs_when_lock_is_free(monkeypatch):
    from app.services import sync_lock
    from app.services.email import poller

    ran: list[bool] = []
    monkeypatch.setattr(poller, "sync_active_accounts", lambda: ran.append(sync_lock.is_held()))
    poller.sync_all_accounts()
    assert ran == [True]
    assert not sync_lock.is_held()


# ---------- UIDVALIDITY ----------


def _fetched(uid: int, message_id: str):
    from app.services.email.imap_client import FetchedEmail

    return FetchedEmail(
        uid=uid,
        message_id=message_id,
        subject=f"Subject {uid}",
        sender="hr@example.com",
        received_at=None,
        body="hello",
    )


@pytest.fixture()
def fake_inbox(monkeypatch):
    """Stub out IMAP and the LLM for poller tests."""
    from app.services.email import poller

    state = {"emails": [], "validity": None, "calls": [], "analyzed": []}

    def fetch(**kwargs):
        state["calls"].append(kwargs)
        return list(state["emails"]), None, state["validity"]

    def analyze(db, *, sender, subject, body):
        state["analyzed"].append(subject)
        return {"is_job_related": False}

    monkeypatch.setattr(poller.imap_client, "fetch_new_emails", fetch)
    monkeypatch.setattr(poller, "analyze_email", analyze)
    monkeypatch.setattr(poller, "get_active_provider", lambda db: object())
    return state


def test_uidvalidity_change_resets_cursor_and_retires_old_uids(client, fake_inbox):
    from app.db import SessionLocal
    from app.models import EmailAccount, ProcessedEmail
    from app.services.email.poller import sync_account

    account_id = _create_account(client)
    with SessionLocal() as db:
        account = db.get(EmailAccount, account_id)
        account.last_seen_uid = 500
        account.uid_validity = 1
        db.add(ProcessedEmail(account_id=account_id, message_uid="3", message_id="<old@x>"))
        db.commit()

    # Server renumbered the folder: uid 3 is now a different message.
    fake_inbox["validity"] = 2
    fake_inbox["emails"] = [_fetched(3, "<new@x>"), _fetched(4, "<newer@x>")]

    with SessionLocal() as db:
        sync_account(db, db.get(EmailAccount, account_id))

    assert fake_inbox["calls"][0]["uid_validity"] == 1
    assert fake_inbox["analyzed"] == ["Subject 3", "Subject 4"]
    with SessionLocal() as db:
        account = db.get(EmailAccount, account_id)
        assert account.uid_validity == 2
        assert account.last_seen_uid == 4
        uids = sorted(p.message_uid for p in db.query(ProcessedEmail).all())
        assert uids == ["1:3", "3", "4"]


def test_uidvalidity_first_seen_is_recorded_without_reset(client, fake_inbox):
    from app.db import SessionLocal
    from app.models import EmailAccount, ProcessedEmail
    from app.services.email.poller import sync_account

    account_id = _create_account(client)
    with SessionLocal() as db:
        db.get(EmailAccount, account_id).last_seen_uid = 10
        db.add(ProcessedEmail(account_id=account_id, message_uid="11", message_id="<a@x>"))
        db.commit()

    fake_inbox["validity"] = 77
    fake_inbox["emails"] = [_fetched(11, "<a@x>"), _fetched(12, "<b@x>")]

    with SessionLocal() as db:
        sync_account(db, db.get(EmailAccount, account_id))

    assert fake_inbox["analyzed"] == ["Subject 12"]  # 11 was already processed
    with SessionLocal() as db:
        account = db.get(EmailAccount, account_id)
        assert account.uid_validity == 77
        assert account.last_seen_uid == 12
        uids = sorted(p.message_uid for p in db.query(ProcessedEmail).all())
        assert uids == ["11", "12"]


def test_migration_adds_uid_validity_column(client):
    from app.db import engine, run_migrations

    with engine.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE email_accounts DROP COLUMN uid_validity")
        conn.exec_driver_sql("UPDATE alembic_version SET version_num = '0001_baseline'")
    run_migrations()
    with engine.begin() as conn:
        cols = {r[1] for r in conn.exec_driver_sql("PRAGMA table_info(email_accounts)")}
    assert "uid_validity" in cols


# ---------- IMAP client ----------


def _raw_message(uid: int, *, attachment: bool = False) -> bytes:
    msg = EmailMessage()
    msg["Subject"] = f"Message {uid}"
    msg["From"] = "hr@example.com"
    msg["Message-ID"] = f"<{uid}@example.com>"
    msg.set_content("Thanks for applying.")
    if attachment:
        msg.add_attachment(b"%PDF-1.4 binary", maintype="application", subtype="pdf",
                           filename="offer.pdf")
        msg.add_attachment("secret notes", filename="notes.txt")
    return msg.as_bytes()


class FakeImap:
    def __init__(self, uids, validity, sizes=None):
        self.uids = uids
        self.validity = validity
        self.sizes = sizes or {}
        self.commands: list[tuple] = []

    def select(self, folder, readonly=False):
        return "OK", [str(len(self.uids)).encode()]

    def response(self, code):
        return code, [str(self.validity).encode()]

    def uid(self, command, *args):
        self.commands.append((command, *args))
        if command == "search":
            criteria = args[1]
            if criteria == "ALL":
                found = self.uids
            else:
                low = int(criteria.split()[1].split(":")[0])
                found = [u for u in self.uids if u >= low]
            return "OK", [" ".join(str(u) for u in found).encode()]
        uid = int(args[0])
        size = self.sizes.get(uid, 100)
        header = f"1 (UID {uid} RFC822.SIZE {size} BODY[]<0> {{100}}".encode()
        return "OK", [(header, _raw_message(uid, attachment=True)), b")"]

    def logout(self):
        pass


def _fetch(monkeypatch, conn, **kwargs):
    from app.services.email import imap_client

    monkeypatch.setattr(imap_client, "_connect", lambda *a, **k: conn)
    params = dict(host="h", port=993, username="u", password="p", use_ssl=True,
                  folder="INBOX", last_seen_uid=None, limit=25)
    params.update(kwargs)
    return imap_client.fetch_new_emails(**params)


def test_fetch_peeks_with_a_size_cap_and_skips_attachments(monkeypatch):
    from app.services.email import imap_client

    conn = FakeImap([7], validity=9, sizes={7: imap_client.MAX_FETCH_BYTES * 5})
    emails, max_uid, validity = _fetch(monkeypatch, conn)

    fetches = [c for c in conn.commands if c[0] == "fetch"]
    assert fetches == [
        ("fetch", "7", f"(RFC822.SIZE BODY.PEEK[]<0.{imap_client.MAX_FETCH_BYTES}>)")
    ]
    assert validity == 9 and max_uid == 7
    assert emails[0].body == "Thanks for applying."
    assert emails[0].message_id == "<7@example.com>"


def test_fetch_ignores_cursor_when_uidvalidity_changed(monkeypatch):
    conn = FakeImap(list(range(1, 41)), validity=2)
    emails, _, validity = _fetch(
        monkeypatch, conn, last_seen_uid=100, uid_validity=1, limit=5
    )
    assert ("search", None, "ALL") in conn.commands
    assert [e.uid for e in emails] == [36, 37, 38, 39, 40]  # newest, like a first sync
    assert validity == 2


def test_fetch_keeps_cursor_when_uidvalidity_matches(monkeypatch):
    conn = FakeImap(list(range(1, 41)), validity=1)
    emails, _, _ = _fetch(monkeypatch, conn, last_seen_uid=30, uid_validity=1, limit=5)
    assert ("search", None, "UID 31:*") in conn.commands
    assert [e.uid for e in emails] == [31, 32, 33, 34, 35]


def test_sync_all_endpoint_runs_in_background(client, monkeypatch):
    from app.api import emails
    from app.services import sync_lock

    ran: list[bool] = []
    monkeypatch.setattr(emails, "sync_active_accounts", lambda: ran.append(sync_lock.is_held()))
    r = client.post("/api/email-accounts/sync-all")
    assert r.status_code == 200
    assert r.json()["started"] is True
    _wait_for_unlock()
    assert ran == [True]
