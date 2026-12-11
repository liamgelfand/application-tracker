import imaplib

import pytest

from app.services.email import imap_client


def test_retries_timeout_then_succeeds(monkeypatch):
    calls = []

    def fake(*a, **k):
        calls.append(1)
        if len(calls) < 3:
            raise TimeoutError("The read operation timed out")
        return "conn"

    monkeypatch.setattr(imap_client, "_connect_once", fake)
    monkeypatch.setattr(imap_client.time, "sleep", lambda s: None)
    assert imap_client._connect("h", 993, "u", "p", True) == "conn"
    assert len(calls) == 3


def test_gives_up_after_attempts(monkeypatch):
    monkeypatch.setattr(imap_client, "_connect_once", lambda *a, **k: (_ for _ in ()).throw(TimeoutError("x")))
    monkeypatch.setattr(imap_client.time, "sleep", lambda s: None)
    with pytest.raises(TimeoutError):
        imap_client._connect("h", 993, "u", "p", True)


def test_auth_failure_not_retried(monkeypatch):
    calls = []

    def fake(*a, **k):
        calls.append(1)
        raise imaplib.IMAP4.error("AUTHENTICATIONFAILED")

    monkeypatch.setattr(imap_client, "_connect_once", fake)
    with pytest.raises(imaplib.IMAP4.error):
        imap_client._connect("h", 993, "u", "p", True)
    assert len(calls) == 1
