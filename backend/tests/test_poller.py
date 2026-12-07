"""Inbox poller with IMAP and the analyzer mocked (no network, no LLM)."""
from __future__ import annotations

import logging

import pytest
from sqlalchemy import select

from app.core.security import encrypt
from app.db import SessionLocal
from app.models import EmailAccount, ProcessedEmail, Suggestion
from app.services.email import poller
from app.services.email.imap_client import FetchedEmail
from app.services.llm.service import LLMError

JOB = {
    "is_job_related": True,
    "kind": "new_application",
    "application_id": None,
    "suggested_status": "applied",
    "company": "Acme",
    "title": "Engineer",
    "job_id": None,
    "summary": "Applied to Acme",
    "confidence": 95,
}
NOT_JOB = {"is_job_related": False, "kind": None, "summary": "newsletter", "confidence": 99}


def _mail(uid: int, subject: str | None = None) -> FetchedEmail:
    return FetchedEmail(
        uid=uid,
        message_id=f"<{uid}@x>",
        subject=subject or f"Mail {uid}",
        sender="Acme <jobs@acme.com>",
        received_at=None,
        body="body",
    )


@pytest.fixture()
def db(client):
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def account(db):
    acct = EmailAccount(
        name="Inbox",
        imap_host="imap.example.com",
        username="me@example.com",
        password_encrypted=encrypt("pw"),
        last_seen_uid=10,
    )
    db.add(acct)
    db.commit()
    return acct


@pytest.fixture()
def wire(monkeypatch):
    """Install fake mail and a per-uid analyzer outcome (dict, None or exception)."""

    def install(mails: list[FetchedEmail], outcomes: dict[int, object]):
        analyzed: list[int] = []
        fetch_calls: list[int | None] = []

        def fake_fetch(**kw):
            fetch_calls.append(kw["last_seen_uid"])
            return (
                list(mails),
                max((m.uid for m in mails), default=None),
                kw["uid_validity"],
            )

        def fake_analyze(_db, *, sender, subject, body):
            uid = next(m.uid for m in mails if m.subject == subject)
            analyzed.append(uid)
            outcome = outcomes.get(uid, NOT_JOB)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        monkeypatch.setattr(poller, "get_active_provider", lambda _db: object())
        monkeypatch.setattr(poller.imap_client, "fetch_new_emails", fake_fetch)
        monkeypatch.setattr(poller, "analyze_email", fake_analyze)
        return analyzed, fetch_calls

    return install


def _processed_uids(db, account) -> list[str]:
    return sorted(
        db.execute(
            select(ProcessedEmail.message_uid).where(
                ProcessedEmail.account_id == account.id
            )
        ).scalars(),
        key=int,
    )


def test_success_advances_cursor_and_creates_suggestion(db, account, wire):
    analyzed, _ = wire([_mail(13), _mail(11), _mail(12)], {12: JOB})

    stats = poller.sync_account(db, account)

    assert analyzed == [11, 12, 13]  # processed in UID order
    assert account.last_seen_uid == 13
    assert stats["fetched"] == 3
    assert stats["job_related"] == 1
    assert stats["suggestions"] == 1
    assert _processed_uids(db, account) == ["11", "12", "13"]
    assert db.execute(select(Suggestion)).scalars().one().email_subject == "Mail 12"


def test_failure_stops_cursor_at_success_prefix(db, account, wire):
    """One LLM failure: later mail is processed but the cursor stays before the gap."""
    wire([_mail(11), _mail(12), _mail(13)], {12: LLMError("timeout")})

    stats = poller.sync_account(db, account)

    assert stats["llm_failures"] == 1
    assert not stats["aborted"]
    assert account.last_seen_uid == 11
    # 13 is recorded so the retry skips it, 12 is left for the next sync.
    assert _processed_uids(db, account) == ["11", "13"]


def test_repeated_llm_failures_abort_sync(db, account, wire):
    analyzed, _ = wire(
        [_mail(11), _mail(12), _mail(13), _mail(14)],
        {11: LLMError("down"), 12: LLMError("down")},
    )

    stats = poller.sync_account(db, account)

    assert stats["aborted"] is True
    assert stats["llm_failures"] == poller._MAX_LLM_FAILURES
    assert analyzed == [11, 12]  # stopped before touching the rest
    assert account.last_seen_uid == 10
    assert _processed_uids(db, account) == []


def test_no_llm_for_email_counts_as_failure(db, account, wire):
    wire([_mail(11), _mail(12)], {11: None})

    poller.sync_account(db, account)

    assert account.last_seen_uid == 10
    assert _processed_uids(db, account) == ["12"]


def test_unexpected_error_does_not_crash_sync(db, account, wire):
    wire([_mail(11)], {11: ValueError("bad email")})

    stats = poller.sync_account(db, account)

    assert stats["llm_failures"] == 1
    assert account.last_seen_uid == 10


def test_already_processed_mail_is_skipped(db, account, wire):
    db.add(ProcessedEmail(account_id=account.id, message_uid="11", subject="Mail 11"))
    db.commit()
    analyzed, _ = wire([_mail(11), _mail(12)], {})

    poller.sync_account(db, account)

    assert analyzed == [12]
    assert account.last_seen_uid == 12


def test_low_confidence_creates_no_suggestion(db, account, wire):
    wire([_mail(11)], {11: {**JOB, "confidence": 5}})

    stats = poller.sync_account(db, account)

    assert stats["low_confidence"] == 1
    assert stats["suggestions"] == 0
    assert account.last_seen_uid == 11


def test_skips_without_active_provider(db, account, monkeypatch):
    monkeypatch.setattr(poller, "get_active_provider", lambda _db: None)

    def explode(**_kw):  # pragma: no cover - must never run
        raise AssertionError("fetched mail with no LLM configured")

    monkeypatch.setattr(poller.imap_client, "fetch_new_emails", explode)

    stats = poller.sync_account(db, account)

    assert stats["skipped"] == "no_llm"
    assert account.last_seen_uid == 10


def test_full_batches_keep_draining(db, account, wire):
    mails = [_mail(u) for u in range(11, 14)]
    _, fetch_calls = wire(mails, {})
    # A batch as large as fetch_limit means more may be waiting; the fake
    # returns the same mails again, so the second pass finds nothing new.
    poller.sync_account(db, account, fetch_limit=3)

    assert fetch_calls[:2] == [10, 13]
    assert account.last_seen_uid == 13


def test_info_logs_only_truncated_subject(db, account, wire, caplog):
    secret = "Interview for Jane Doe at 555-0100 " + "x" * 80
    wire([_mail(11, subject=secret)], {11: JOB})

    with caplog.at_level(logging.INFO, logger="tracker.poller"):
        poller.sync_account(db, account)

    info = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert any("uid=11" in m for m in info)
    assert all(secret not in m for m in info)
    assert all("jobs@acme.com" not in m for m in info)
    assert all("Applied to Acme" not in m for m in info)  # LLM summary
