"""Instant sync (IMAP IDLE) watchers with the IMAP connection faked."""
from __future__ import annotations

import io
import time
import zipfile

import pytest

from app.core.security import encrypt
from app.db import SessionLocal
from app.models import EmailAccount
from app.services import sync_lock
from app.services.email import idle

_real_wait_readable = idle._wait_readable


class FakeIdleConn:
    """Scripted server: lines before DONE, then lines after it."""

    def __init__(self, before_done: list[bytes], after_done: list[bytes] | None = None,
                 *, capabilities: bytes = b"IMAP4rev1 IDLE", uid_next: int = 11):
        self.queue = list(before_done)
        self.after_done = after_done or []
        self.sent: list[bytes] = []
        self.capability_line = capabilities
        self.uid_next = uid_next
        self.logged_out = False

    def send(self, data: bytes) -> None:
        self.sent.append(data)
        if data == b"DONE\r\n":
            self.queue.extend(self.after_done)

    def readline(self) -> bytes:
        return self.queue.pop(0) if self.queue else b""

    def capability(self):
        return "OK", [self.capability_line]

    def response(self, code):
        assert code == "UIDNEXT"
        return code, [str(self.uid_next).encode()]

    def logout(self):
        self.logged_out = True


@pytest.fixture(autouse=True)
def readable_when_queued(monkeypatch):
    def wait(conn, timeout):
        if conn.queue:
            return True
        time.sleep(min(timeout, 0.005))
        return False

    monkeypatch.setattr(idle, "_wait_readable", wait)


# ---------- One IDLE command ----------
def test_idle_round_reports_new_mail_and_leaves_idle():
    conn = FakeIdleConn(
        [b"+ idling\r\n", b"* 5 EXISTS\r\n"], [b"IDLE1 OK IDLE terminated\r\n"]
    )
    assert idle.idle_round(conn, idle.threading.Event(), 60, b"IDLE1") is True
    assert conn.sent == [b"IDLE1 IDLE\r\n", b"DONE\r\n"]


def test_idle_round_times_out_quietly_so_it_can_be_reissued():
    conn = FakeIdleConn([b"+ idling\r\n"], [b"IDLE1 OK done\r\n"])
    started = time.monotonic()
    assert idle.idle_round(conn, idle.threading.Event(), 0.05, b"IDLE1") is False
    assert time.monotonic() - started < 2
    assert conn.sent[-1] == b"DONE\r\n"


def test_idle_round_ignores_other_untagged_updates_but_catches_late_exists():
    conn = FakeIdleConn(
        [b"+ idling\r\n", b"* 3 EXPUNGE\r\n"],
        [b"* 4 EXISTS\r\n", b"IDLE1 OK done\r\n"],
    )
    assert idle.idle_round(conn, idle.threading.Event(), 0.05, b"IDLE1") is True


def test_idle_round_stops_promptly_when_asked():
    conn = FakeIdleConn([b"+ idling\r\n"], [b"IDLE1 OK done\r\n"])
    stop = idle.threading.Event()
    stop.set()
    assert idle.idle_round(conn, stop, 600, b"IDLE1") is False
    assert conn.sent[-1] == b"DONE\r\n"


def test_idle_rejected_by_server_means_no_idle_support():
    conn = FakeIdleConn([b"IDLE1 BAD unknown command\r\n"])
    with pytest.raises(idle.NoIdleSupport):
        idle.idle_round(conn, idle.threading.Event(), 60, b"IDLE1")


def test_idle_round_raises_when_connection_drops():
    conn = FakeIdleConn([b"+ idling\r\n", b""])  # readable, then EOF
    with pytest.raises(ConnectionError):
        idle.idle_round(conn, idle.threading.Event(), 60, b"IDLE1")


# ---------- Watcher loop ----------
class Harness:
    """Run a watcher synchronously with connections, waits and syncs faked."""

    def __init__(self, monkeypatch, opens, *, max_waits=10):
        self.watcher = idle.IdleWatcher(1)
        self.waits: list[float] = []
        self.syncs = 0
        self.opens = list(opens)

        def fake_open():
            item = self.opens.pop(0) if self.opens else OSError("no more connections")
            if isinstance(item, Exception):
                raise item
            return item, idle._Target("INBOX", 10)

        def fake_wait(seconds):
            self.waits.append(seconds)
            if len(self.waits) >= max_waits:
                self.watcher.stop()
            return self.watcher.stop_event.is_set()

        def fake_sync(_account_id):
            assert sync_lock.is_held()
            self.syncs += 1

        monkeypatch.setattr(self.watcher, "_open", fake_open)
        monkeypatch.setattr(self.watcher, "_wait", fake_wait)
        monkeypatch.setattr(idle, "_run_sync", fake_sync)


def test_errors_back_off_exponentially_up_to_the_cap(monkeypatch):
    h = Harness(monkeypatch, [], max_waits=12)
    h.watcher.run()
    assert h.waits[:5] == [5, 10, 20, 40, 80]
    assert max(h.waits) == idle.MAX_BACKOFF_SECONDS
    assert h.syncs == 0


def test_backoff_resets_after_a_successful_connection(monkeypatch):
    conn = FakeIdleConn([])
    h = Harness(monkeypatch, [OSError("down"), OSError("down"), conn])

    def one_round(conn, stop, seconds, tag):
        assert seconds <= 25 * 60  # re-issued inside the servers' cutoff
        h.watcher.stop()
        return False

    monkeypatch.setattr(idle, "idle_round", one_round)
    h.watcher.run()
    assert h.waits == [5, 10]
    assert h.watcher.backoff == idle.MIN_BACKOFF_SECONDS
    assert conn.logged_out


def test_new_mail_during_idle_runs_a_sync_under_the_lock(monkeypatch):
    conn = FakeIdleConn([])
    h = Harness(monkeypatch, [conn])
    rounds = iter([True, False])

    def fake_round(conn, stop, seconds, tag):
        result = next(rounds)
        if not result:
            h.watcher.stop()
        return result

    monkeypatch.setattr(idle, "idle_round", fake_round)
    h.watcher.run()
    assert h.syncs == 1
    assert not sync_lock.is_held()


def test_reconnect_catches_up_on_mail_missed_while_disconnected(monkeypatch):
    first, second = FakeIdleConn([]), FakeIdleConn([], uid_next=15)
    h = Harness(monkeypatch, [first, second])
    calls = iter([ConnectionError("dropped"), False])

    def fake_round(conn, stop, seconds, tag):
        result = next(calls)
        if isinstance(result, Exception):
            raise result
        h.watcher.stop()
        return result

    monkeypatch.setattr(idle, "idle_round", fake_round)
    h.watcher.run()
    # No sync on the first (startup) connection; one after reconnecting.
    assert h.syncs == 1
    assert h.waits == [idle.MIN_BACKOFF_SECONDS]


def test_server_without_idle_falls_back_to_polling(monkeypatch):
    no_idle = FakeIdleConn([], capabilities=b"IMAP4rev1", uid_next=12)
    up_to_date = FakeIdleConn([], capabilities=b"IMAP4rev1", uid_next=11)
    h = Harness(
        monkeypatch, [no_idle, no_idle, OSError("blip"), up_to_date], max_waits=4
    )
    monkeypatch.setattr(
        idle, "idle_round", lambda *a: pytest.fail("IDLE must not be sent")
    )
    h.watcher.run()
    # Poll, error backoff, poll (backoff reset), error backoff again.
    assert h.waits == [idle.POLL_FALLBACK_SECONDS, 5, idle.POLL_FALLBACK_SECONDS, 5]
    assert h.syncs == 1  # uid_next 12 > last_seen 10 + 1; 11 means nothing new


def test_sync_waits_for_a_busy_lock(monkeypatch):
    h = Harness(monkeypatch, [])
    assert sync_lock.try_acquire()
    try:
        def release_on_second_wait(seconds):
            h.waits.append(seconds)
            if len(h.waits) == 2:
                sync_lock.release()
            return False

        monkeypatch.setattr(h.watcher, "_wait", release_on_second_wait)
        h.watcher._sync()
    finally:
        if sync_lock.is_held() and h.syncs == 0:
            sync_lock.release()
    assert h.waits == [idle.BUSY_RETRY_SECONDS] * 2
    assert h.syncs == 1
    assert not sync_lock.is_held()


def test_sync_gives_up_when_stopped_while_busy(monkeypatch):
    h = Harness(monkeypatch, [], max_waits=1)
    assert sync_lock.try_acquire()
    try:
        h.watcher._sync()
    finally:
        sync_lock.release()
    assert h.syncs == 0


def test_watcher_exits_when_account_no_longer_wants_instant_sync(client):
    db = SessionLocal()
    try:
        account = EmailAccount(
            name="x", imap_host="h", username="u",
            password_encrypted=encrypt("p"), instant_sync=False,
        )
        db.add(account)
        db.commit()
        watcher = idle.IdleWatcher(account.id)
    finally:
        db.close()
    watcher.run()  # returns at once instead of retrying forever
    assert not watcher.stop_event.is_set()


# ---------- Registry / lifecycle ----------
class FakeWatcher:
    instances: list[FakeWatcher] = []

    def __init__(self, account_id):
        self.account_id = account_id
        self.alive = False
        FakeWatcher.instances.append(self)

    def start(self):
        self.alive = True

    def stop(self):
        self.alive = False

    def is_alive(self):
        return self.alive

    def join(self, timeout=None):
        pass


@pytest.fixture()
def fake_watchers(client, monkeypatch):
    FakeWatcher.instances = []
    monkeypatch.setattr(idle, "IdleWatcher", FakeWatcher)
    yield FakeWatcher.instances
    idle._stop_all(0)


def _account(db, **kw) -> EmailAccount:
    fields = dict(name="x", imap_host="h", username="u", password_encrypted=encrypt("p"))
    fields.update(kw)
    account = EmailAccount(**fields)
    db.add(account)
    db.commit()
    return account


def test_refresh_runs_one_watcher_per_instant_sync_account(fake_watchers):
    db = SessionLocal()
    try:
        wanted = _account(db, instant_sync=True)
        _account(db, instant_sync=False)
        _account(db, instant_sync=True, active=False)
        _account(db, instant_sync=True, auth_type="oauth_google", password_encrypted=None)

        idle.refresh()
        assert [w.account_id for w in fake_watchers] == [wanted.id]
        idle.refresh()
        assert len(fake_watchers) == 1  # already running

        idle.refresh(restart=wanted.id)
        assert [w.alive for w in fake_watchers] == [False, True]

        wanted.instant_sync = False
        db.commit()
        idle.refresh()
        assert not any(w.alive for w in fake_watchers)
    finally:
        db.close()


def test_shutdown_stops_watchers_and_blocks_new_ones(fake_watchers):
    db = SessionLocal()
    try:
        _account(db, instant_sync=True)
    finally:
        db.close()
    idle.refresh()
    try:
        idle.shutdown(timeout=0)
        assert not any(w.alive for w in fake_watchers)
        idle.refresh()
        assert len(fake_watchers) == 1
    finally:
        idle.start()
    assert len(fake_watchers) == 2


def test_no_watchers_run_during_a_restore(client, fake_watchers, monkeypatch):
    from app.api import backup

    db = SessionLocal()
    try:
        _account(db, instant_sync=True)
    finally:
        db.close()
    idle.refresh()
    during: list = []

    def fake_restore(archive, names):
        during.append((idle._suspended, [w.alive for w in fake_watchers]))
        idle.refresh()  # e.g. an account edit racing the restore
        during.append(len(fake_watchers))

    monkeypatch.setattr(backup, "_restore_archive", fake_restore)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("tracker.db", b"x")
    r = client.post(
        "/api/backup/restore",
        files={"file": ("b.zip", buffer.getvalue(), "application/zip")},
    )
    assert r.status_code == 200
    assert during == [(True, [False]), 1]
    assert fake_watchers[-1].alive  # back on afterwards


def test_wait_readable_counts_bytes_buffered_by_ssl():
    class Sock:
        def pending(self):
            return 5

    class Conn:
        def socket(self):
            return Sock()

    assert _real_wait_readable(Conn(), 0) is True


def test_wait_readable_sees_lines_buffered_by_the_line_reader():
    """The '+ idling' and '* N EXISTS' lines arrive together: the first readline
    buffers both, and the raw socket then looks idle."""
    import socket

    server, client_sock = socket.socketpair()

    class Conn:
        def __init__(self):
            self.sock = client_sock
            self.file = client_sock.makefile("rb")

        def socket(self):
            return self.sock

        def readline(self):
            return self.file.readline()

    conn = Conn()
    try:
        server.sendall(b"+ idling\r\n* 5 EXISTS\r\n")
        assert conn.readline() == b"+ idling\r\n"
        assert _real_wait_readable(conn, 0) is True
        assert conn.readline() == b"* 5 EXISTS\r\n"
        # Empty buffer and silent socket: returns immediately, not readable.
        started = time.monotonic()
        assert _real_wait_readable(conn, 0) is False
        assert time.monotonic() - started < 1
        assert client_sock.gettimeout() is None  # blocking mode restored
    finally:
        conn.file.close()
        server.close()
        client_sock.close()
