"""IMAP client with imaplib mocked out (no network)."""
from __future__ import annotations

from email.message import EmailMessage

import pytest

from app.services.email import imap_client


def _raw(subject: str, *, body: str = "Hello", html: str | None = None,
         sender: str = "Acme <jobs@acme.com>", date: str | None = None) -> bytes:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["Message-ID"] = f"<{abs(hash(subject))}@acme.com>"
    if date:
        msg["Date"] = date
    msg.set_content(body)
    if html is not None:
        msg.add_alternative(html, subtype="html")
    return msg.as_bytes()


class FakeIMAP:
    """Just enough of imaplib.IMAP4 for fetch_new_emails/test_connection."""

    def __init__(self, messages: dict[int, bytes], *, select_status="OK",
                 login_error: Exception | None = None):
        self.messages = messages
        self.select_status = select_status
        self.login_error = login_error
        self.searches: list[str] = []
        self.fetched: list[str] = []
        self.logged_out = False
        self.readonly = None

    def login(self, _user, _password):
        if self.login_error:
            raise self.login_error

    def select(self, _folder, readonly=False):
        self.readonly = readonly
        return self.select_status, [b""]

    def response(self, code):
        assert code == "UIDVALIDITY"
        return code, [b"42"]

    def uid(self, command, *args):
        if command == "search":
            criteria = args[1]
            self.searches.append(criteria)
            uids = sorted(self.messages)
            if criteria.startswith("UID "):
                low = int(criteria.split()[1].split(":")[0])
                # Real servers return the last UID for "N:*" even when N is past it.
                uids = [u for u in uids if u >= low] or uids[-1:]
            return "OK", [" ".join(str(u) for u in uids).encode()]
        if command == "fetch":
            uid = args[0]
            self.fetched.append(uid)
            return "OK", [(f"{uid} (BODY[] {{1}}".encode(), self.messages[int(uid)]), b")"]
        raise AssertionError(command)

    def logout(self):
        self.logged_out = True


@pytest.fixture()
def fake(monkeypatch):
    holder: dict = {}

    def install(conn: FakeIMAP) -> FakeIMAP:
        holder["conn"] = conn
        monkeypatch.setattr(imap_client.imaplib, "IMAP4_SSL", lambda *a, **kw: conn)
        monkeypatch.setattr(imap_client.imaplib, "IMAP4", lambda *a, **kw: conn)
        return conn

    return install


def _fetch(last_seen_uid, limit=25):
    return imap_client.fetch_new_emails(
        host="imap.example.com", port=993, username="u", password="p",
        use_ssl=True, folder="INBOX", last_seen_uid=last_seen_uid, limit=limit,
    )


def test_first_sync_takes_most_recent(fake):
    conn = fake(FakeIMAP({u: _raw(f"Mail {u}") for u in range(1, 11)}))
    emails, max_uid, validity = _fetch(None, limit=3)
    assert [e.uid for e in emails] == [8, 9, 10]
    assert max_uid == 10
    assert validity == 42
    assert conn.searches == ["ALL"]
    assert conn.readonly is True
    assert conn.logged_out


def test_incremental_sync_takes_oldest_unseen(fake):
    conn = fake(FakeIMAP({u: _raw(f"Mail {u}") for u in range(1, 11)}))
    emails, max_uid, _ = _fetch(4, limit=3)
    assert [e.uid for e in emails] == [5, 6, 7]
    assert max_uid == 7
    assert conn.searches == ["UID 5:*"]


def test_already_seen_uid_is_not_refetched(fake):
    """'N:*' returns the last message even when nothing is newer."""
    conn = fake(FakeIMAP({u: _raw(f"Mail {u}") for u in range(1, 4)}))
    emails, max_uid, _ = _fetch(3)
    assert emails == []
    assert max_uid == 3
    assert conn.fetched == []


def test_parses_headers_and_body(fake):
    fake(FakeIMAP({
        7: _raw(
            "=?utf-8?q?Caf=C3=A9_role?=",
            body="Plain body",
            date="Mon, 02 Mar 2026 10:00:00 +0200",
        )
    }))
    (msg,), _, _ = _fetch(None)
    assert msg.subject == "Café role"
    assert msg.sender == "Acme <jobs@acme.com>"
    assert msg.body == "Plain body"
    # Converted to naive UTC.
    assert msg.received_at.isoformat() == "2026-03-02T08:00:00"


def test_html_only_body_is_converted_to_text():
    msg = EmailMessage()
    msg["Subject"] = "x"
    msg.set_content("<p>Hello <b>there</b></p>", subtype="html")
    assert imap_client._extract_body(msg) == "Hello there"


def test_plain_part_preferred_over_html():
    from email import message_from_bytes

    msg = message_from_bytes(_raw("x", body="plain text", html="<p>html text</p>"))
    assert imap_client._extract_body(msg) == "plain text"


def test_select_failure_returns_nothing(fake):
    fake(FakeIMAP({1: _raw("a")}, select_status="NO"))
    assert _fetch(5) == ([], 5, None)


def test_connection_ok_and_login_failure(fake):
    fake(FakeIMAP({}))
    assert imap_client.test_connection("h", 993, "u", "p", True) == (
        True, "Connection successful."
    )

    fake(FakeIMAP({}, login_error=RuntimeError("bad creds")))
    ok, message = imap_client.test_connection("h", 993, "u", "p", True)
    assert not ok and "bad creds" in message


def test_connection_reports_missing_folder(fake):
    fake(FakeIMAP({}, select_status="NO"))
    ok, message = imap_client.test_connection("h", 993, "u", "p", False, folder="Jobs")
    assert not ok and "Jobs" in message
