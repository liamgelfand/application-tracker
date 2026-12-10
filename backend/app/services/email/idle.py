"""Instant sync: one IMAP IDLE watcher thread per account that opts in.

A watcher keeps a read-only connection on the account's folder and IDLEs
(RFC 2177). When the server reports new mail it runs the normal sync under
the shared sync lock, so it never overlaps a scheduled sync, Sync Now or a
backup restore. IDLE is re-issued well inside the servers' 29-minute cutoff;
connection errors back off exponentially; servers without IDLE are polled.
"""
from __future__ import annotations

import imaplib
import logging
import re
import select
import ssl
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from sqlalchemy import select as sql_select

from ...db import SessionLocal
from ...models import EmailAccount
from .. import sync_lock, sync_progress
from . import imap_client, oauth

logger = logging.getLogger("tracker.idle")

IDLE_RENEW_SECONDS = 24 * 60
POLL_FALLBACK_SECONDS = 300
MIN_BACKOFF_SECONDS = 5.0
MAX_BACKOFF_SECONDS = 15 * 60.0
# How often a waiting watcher checks whether it should stop.
_WAIT_SLICE_SECONDS = 1.0
# A new-mail sync that finds another sync running retries for ~5 minutes.
BUSY_RETRY_SECONDS = 10.0
BUSY_RETRIES = 30

_EXISTS_RE = re.compile(rb"^\* \d+ EXISTS", re.IGNORECASE)


class NoIdleSupport(Exception):
    """The server doesn't advertise IDLE."""


class _Retired(Exception):
    """The account was deleted, deactivated or had instant sync turned off."""


@dataclass
class _Target:
    folder: str
    last_seen_uid: int | None


def _buffered(conn: imaplib.IMAP4) -> bool:
    """True if imaplib's line reader already holds unread bytes.

    readline() goes through a buffered file, so a server burst like
    "+ idling" + "* N EXISTS" in one segment leaves the second line in that
    buffer where select() on the raw socket can't see it. Peek with the socket
    non-blocking so an empty buffer returns at once instead of waiting.
    """
    reader = getattr(conn, "file", None)
    if reader is None:
        return False
    sock = conn.socket()
    previous = sock.gettimeout()
    sock.settimeout(0.0)
    try:
        return bool(reader.peek(1))
    except (BlockingIOError, ssl.SSLWantReadError, TimeoutError):
        return False
    finally:
        sock.settimeout(previous)


def _wait_readable(conn: imaplib.IMAP4, timeout: float) -> bool:
    if _buffered(conn):
        return True
    sock = conn.socket()
    pending = getattr(sock, "pending", None)  # bytes already decrypted by SSL
    if pending is not None and pending():
        return True
    readable, _, _ = select.select([sock], [], [], timeout)
    return bool(readable)


def _supports_idle(conn: imaplib.IMAP4) -> bool:
    # Ask again after authenticating: some servers only list IDLE then.
    try:
        status, data = conn.capability()
        if status == "OK" and data and data[0]:
            return b"IDLE" in data[0].upper().split()
    except imaplib.IMAP4.error:
        pass
    return "IDLE" in getattr(conn, "capabilities", ())


def _uid_next(conn: imaplib.IMAP4) -> int | None:
    """UIDNEXT reported by the last SELECT."""
    try:
        _, data = conn.response("UIDNEXT")
        if data and data[0] is not None:
            return int(data[0])
    except (ValueError, TypeError):
        pass
    return None


def _has_unsynced_mail(conn: imaplib.IMAP4, last_seen_uid: int | None) -> bool:
    uid_next = _uid_next(conn)
    if uid_next is None:
        return True  # can't tell; a sync with nothing new is cheap
    return last_seen_uid is None or uid_next > last_seen_uid + 1


def idle_round(
    conn: imaplib.IMAP4, stop: threading.Event, seconds: float, tag: bytes
) -> bool:
    """Run one IDLE command for up to `seconds`.

    Returns True as soon as the server reports new mail (or on the way out of
    IDLE if it reported some then). Raises on protocol or connection errors.
    """
    conn.send(tag + b" IDLE\r\n")
    new_mail = False
    while True:
        line = conn.readline()
        if not line:
            raise ConnectionError("Server closed the connection")
        if line.startswith(b"+"):
            break
        if line.startswith(tag):
            raise NoIdleSupport(line.decode(errors="replace").strip())
        new_mail = new_mail or bool(_EXISTS_RE.match(line))

    deadline = time.monotonic() + seconds
    while not new_mail and not stop.is_set():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        if not _wait_readable(conn, min(_WAIT_SLICE_SECONDS, remaining)):
            continue
        line = conn.readline()
        if not line:
            raise ConnectionError("Server closed the connection")
        new_mail = bool(_EXISTS_RE.match(line))

    conn.send(b"DONE\r\n")
    while True:
        line = conn.readline()
        if not line:
            raise ConnectionError("Server closed the connection")
        if line.startswith(tag + b" "):
            if not line[len(tag) + 1:].upper().startswith(b"OK"):
                raise imaplib.IMAP4.error(line.decode(errors="replace").strip())
            return new_mail
        new_mail = new_mail or bool(_EXISTS_RE.match(line))


def _run_sync(account_id: int) -> None:
    """The regular sync path for one account. Caller holds the sync lock."""
    from .poller import sync_account

    db = SessionLocal()
    try:
        account = db.get(EmailAccount, account_id)
        if account is None:
            return
        stats = sync_account(db, account)
        logger.info("Instant sync of account %s: %s", account.name, stats)
    finally:
        db.close()


class IdleWatcher(threading.Thread):
    def __init__(self, account_id: int) -> None:
        super().__init__(name=f"imap-idle-{account_id}", daemon=True)
        self.account_id = account_id
        self.stop_event = threading.Event()
        self.backoff = MIN_BACKOFF_SECONDS
        self._tags = 0
        self._connected_before = False

    def stop(self) -> None:
        self.stop_event.set()

    # ---------- main loop ----------
    def run(self) -> None:
        while not self.stop_event.is_set():
            try:
                self._watch()
                return
            except _Retired:
                return
            except NoIdleSupport:
                logger.info(
                    "Server for account %s has no IDLE; polling every %ss instead",
                    self.account_id, POLL_FALLBACK_SECONDS,
                )
                self._poll()
                return
            except Exception as exc:  # noqa: BLE001 - keep the watcher alive
                logger.warning(
                    "Instant sync for account %s failed: %s; retrying in %ss",
                    self.account_id, exc, int(self.backoff),
                )
                if self._wait(self.backoff):
                    return
                self._grow_backoff()

    def _watch(self) -> None:
        conn, target = self._open()
        try:
            if not _supports_idle(conn):
                raise NoIdleSupport()
            # Mail that arrived while we were reconnecting. The first
            # connection skips this: no sync on app startup (see scheduler).
            if self._connected_before and _has_unsynced_mail(conn, target.last_seen_uid):
                self._sync()
            self._connected_before = True
            self.backoff = MIN_BACKOFF_SECONDS
            while not self.stop_event.is_set():
                if idle_round(conn, self.stop_event, IDLE_RENEW_SECONDS, self._next_tag()):
                    self._sync()
        finally:
            _logout(conn)

    def _poll(self) -> None:
        while True:
            try:
                conn, target = self._open()
                try:
                    if _has_unsynced_mail(conn, target.last_seen_uid):
                        self._sync()
                finally:
                    _logout(conn)
                self.backoff = MIN_BACKOFF_SECONDS
                delay = float(POLL_FALLBACK_SECONDS)
            except _Retired:
                return
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Polling account %s failed: %s; retrying in %ss",
                    self.account_id, exc, int(self.backoff),
                )
                delay = self.backoff
                self._grow_backoff()
            if self._wait(delay):
                return

    # ---------- helpers ----------
    def _open(self) -> tuple[imaplib.IMAP4, _Target]:
        db = SessionLocal()
        try:
            account = db.get(EmailAccount, self.account_id)
            if account is None or not account.active or not account.instant_sync:
                raise _Retired()
            password, token = oauth.imap_credentials(db, account)
            host, port, username, use_ssl = (
                account.imap_host, account.imap_port, account.username, account.use_ssl,
            )
            target = _Target(account.folder, account.last_seen_uid)
        finally:
            db.close()

        conn = imap_client._connect(host, port, username, password, use_ssl, oauth_token=token)
        try:
            status, _ = conn.select(target.folder, readonly=True)
            if status != "OK":
                raise imaplib.IMAP4.error(f"Could not open folder '{target.folder}'")
        except Exception:
            _logout(conn)
            raise
        return conn, target

    def _sync(self) -> None:
        """Run the regular sync once the lock is free (a restore or another
        sync may hold it)."""
        for _ in range(BUSY_RETRIES):
            if self.stop_event.is_set():
                return
            if sync_lock.try_acquire():
                try:
                    _run_sync(self.account_id)
                except Exception as exc:  # noqa: BLE001
                    logger.exception("Instant sync failed: %s", exc)
                    sync_progress.fail(f"Sync failed: {exc}")
                finally:
                    sync_lock.release()
                return
            if self._wait(BUSY_RETRY_SECONDS):
                return
        logger.info(
            "Sync still busy; new mail on account %s waits for the next sync",
            self.account_id,
        )

    def _wait(self, seconds: float) -> bool:
        """Sleep, waking early on stop. True when stopping."""
        return self.stop_event.wait(seconds)

    def _grow_backoff(self) -> None:
        self.backoff = min(self.backoff * 2, MAX_BACKOFF_SECONDS)

    def _next_tag(self) -> bytes:
        self._tags += 1
        return b"IDLE%d" % self._tags


def _logout(conn: imaplib.IMAP4) -> None:
    try:
        conn.logout()
    except Exception:  # noqa: BLE001
        pass


# ---------- watcher registry ----------
_watchers: dict[int, IdleWatcher] = {}
_registry_lock = threading.Lock()
# Set while the app is shutting down or a restore swaps the database.
_suspended = True


def _wanted_account_ids() -> set[int]:
    db = SessionLocal()
    try:
        accounts = db.execute(
            sql_select(EmailAccount).where(
                EmailAccount.active.is_(True), EmailAccount.instant_sync.is_(True)
            )
        ).scalars()
        return {
            a.id
            for a in accounts
            if (a.oauth_refresh_token_encrypted if oauth.is_oauth(a) else a.password_encrypted)
        }
    finally:
        db.close()


def refresh(restart: int | None = None) -> None:
    """Start/stop watchers to match the accounts. `restart` forces one
    account's watcher to reconnect (e.g. after its settings changed)."""
    with _registry_lock:
        if _suspended:
            return
        try:
            wanted = _wanted_account_ids()
        except Exception as exc:  # noqa: BLE001 - never break the caller
            logger.warning("Could not load instant-sync accounts: %s", exc)
            return
        for account_id, watcher in list(_watchers.items()):
            if account_id not in wanted or account_id == restart or not watcher.is_alive():
                watcher.stop()
                del _watchers[account_id]
        for account_id in wanted - set(_watchers):
            watcher = IdleWatcher(account_id)
            _watchers[account_id] = watcher
            watcher.start()


def _stop_all(timeout: float) -> None:
    with _registry_lock:
        watchers = list(_watchers.values())
        _watchers.clear()
    for watcher in watchers:
        watcher.stop()
    deadline = time.monotonic() + timeout
    for watcher in watchers:
        watcher.join(max(0.0, deadline - time.monotonic()))


def start() -> None:
    global _suspended
    with _registry_lock:
        _suspended = False
    refresh()


def shutdown(timeout: float = 5.0) -> None:
    global _suspended
    with _registry_lock:
        _suspended = True
    _stop_all(timeout)


@contextmanager
def suspended() -> Iterator[None]:
    """No watchers while the body runs (a backup restore)."""
    global _suspended
    with _registry_lock:
        was_suspended = _suspended
        _suspended = True
    _stop_all(5.0)
    try:
        yield
    finally:
        with _registry_lock:
            _suspended = was_suspended
        refresh()
