"""Email analyzer: prompt candidate selection with a mocked LLM (no network)."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app.db import SessionLocal
from app.models import Application, ApplicationStatus
from app.services.email import analyzer


@pytest.fixture()
def db(client):
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def llm(monkeypatch):
    """Capture prompts sent to the LLM and return a canned classification."""
    calls: list[list[dict]] = []
    reply: dict = {
        "company": None,
        "title": None,
        "job_id": None,
        "is_job_related": True,
        "kind": "note",
        "application_id": None,
        "suggested_status": None,
        "summary": "ok",
        "confidence": 90,
    }

    def fake_complete_json(_db, messages, **_kw):
        calls.append(messages)
        return dict(reply)

    monkeypatch.setattr(analyzer, "get_active_provider", lambda _db: object())
    monkeypatch.setattr(analyzer, "complete_json", fake_complete_json)
    return calls, reply


def _seed(db, company: str, n: int, *, start: datetime, title_prefix="Role") -> list[int]:
    ids = []
    for i in range(n):
        a = Application(
            company=company,
            title=f"{title_prefix} {i}",
            status=ApplicationStatus.applied,
            updated_at=start + timedelta(minutes=i),
        )
        db.add(a)
        db.flush()
        ids.append(a.id)
    db.commit()
    return ids


def _app_lines(messages: list[dict]) -> list[str]:
    user = messages[1]["content"]
    block = user.split("\n\nEmail to analyze:")[0]
    return [line for line in block.splitlines()[1:] if " | " in line]


def _ids(lines: list[str]) -> list[int]:
    return [int(line.split(" | ")[0]) for line in lines]


def _analyze(db, *, sender: str, subject: str, body: str = "Hello, a quick update."):
    return analyzer.analyze_email(db, sender=sender, subject=subject, body=body)


BASE = datetime(2026, 1, 1)


def test_only_same_company_rows_are_sent(db, llm):
    calls, _ = llm
    ibm = _seed(db, "IBM", 3, start=BASE)
    _seed(db, "Globex", 40, start=BASE)

    _analyze(db, sender="IBM Careers <noreply@ibm.com>", subject="Update on your candidacy")

    lines = _app_lines(calls[0])
    assert sorted(_ids(lines)) == sorted(ibm)
    assert all("Globex" not in line for line in lines)


def test_same_company_rows_capped_newest_first(db, llm):
    calls, _ = llm
    ids = _seed(db, "Initech", 30, start=BASE)
    _seed(db, "Globex", 5, start=BASE)

    _analyze(db, sender="Initech Talent <jobs@initech.com>", subject="Next steps")

    sent = _ids(_app_lines(calls[0]))
    assert len(sent) == analyzer.MAX_PROMPT_CANDIDATES
    # Most recently updated first: the last-seeded rows.
    assert sent == list(reversed(ids))[: analyzer.MAX_PROMPT_CANDIDATES]


def test_unknown_company_sends_small_recent_set(db, llm):
    calls, _ = llm
    _seed(db, "Globex", 30, start=BASE)

    _analyze(db, sender="Someone <someone@example.org>", subject="Checking in")

    sent = _app_lines(calls[0])
    assert len(sent) == analyzer.FALLBACK_PROMPT_CANDIDATES


def test_no_applications_sends_placeholder(db, llm):
    calls, _ = llm
    _analyze(db, sender="Someone <someone@example.org>", subject="Checking in")
    assert "(none yet)" in calls[0][1]["content"]


@pytest.mark.parametrize(
    "company, sender, subject",
    [
        # Company only in the subject, sent through an ATS domain.
        ("Acme Robotics", "Workday <noreply@myworkday.com>", "Acme Robotics: next steps"),
        # Punctuated company name.
        ("J.P. Morgan", "Recruiting <r@jpmchase.com>", "Your J.P. Morgan interview"),
        # Multi-word company that only appears as a domain.
        ("Red Hat", "Talent <talent@redhat.com>", "Following up"),
    ],
)
def test_company_matching_variants(db, llm, company, sender, subject):
    calls, _ = llm
    target = _seed(db, company, 1, start=BASE)
    _seed(db, "Globex", 15, start=BASE + timedelta(days=1))

    _analyze(db, sender=sender, subject=subject)

    assert _ids(_app_lines(calls[0])) == target


def test_prompt_is_much_smaller_than_full_list(db, llm):
    calls, _ = llm
    _seed(db, "IBM", 2, start=BASE)
    for i in range(200):
        _seed(db, f"Company{i}", 1, start=BASE)

    _analyze(db, sender="IBM <noreply@ibm.com>", subject="Update on your candidacy")

    assert len(_app_lines(calls[0])) == 2
    assert len(calls[0][1]["content"]) < 6000


def test_llm_result_and_regex_job_id_fallback(db, llm):
    calls, reply = llm
    ids = _seed(db, "IBM", 1, start=BASE)
    reply.update({"kind": "status_change", "application_id": ids[0]})

    result = _analyze(
        db,
        sender="IBM <noreply@ibm.com>",
        subject="Update on your candidacy",
        body="Re: 128506 - Software Developer. We would like to move forward.",
    )

    assert result["application_id"] == ids[0]
    assert result["job_id"] == "128506"


def test_no_provider_returns_none_without_calling_llm(db, monkeypatch):
    monkeypatch.setattr(analyzer, "get_active_provider", lambda _db: None)

    def explode(*_a, **_kw):  # pragma: no cover - must never run
        raise AssertionError("called the LLM with no provider")

    monkeypatch.setattr(analyzer, "complete_json", explode)
    assert _analyze(db, sender="a@b.com", subject="Checking in") is None


def test_blocked_and_otp_emails_skip_llm(db, monkeypatch):
    def explode(*_a, **_kw):  # pragma: no cover - must never run
        raise AssertionError("called the LLM for a prefiltered email")

    monkeypatch.setattr(analyzer, "complete_json", explode)
    otp = _analyze(
        db,
        sender="Acme <no-reply@acme.com>",
        subject="Your verification code",
        body="Enter this code to continue: 123456",
    )
    assert otp["is_job_related"] is False


def test_fastpath_matches_existing_role_without_llm(db, monkeypatch):
    def explode(*_a, **_kw):  # pragma: no cover - must never run
        raise AssertionError("fastpath email reached the LLM")

    monkeypatch.setattr(analyzer, "complete_json", explode)
    a = Application(company="Notion", title="Software Engineer", status=ApplicationStatus.saved)
    db.add(a)
    db.commit()

    result = _analyze(
        db,
        sender="Notion <no-reply@notion.so>",
        subject="Thank you for applying to Notion",
        body="Thanks for applying for the Software Engineer role.",
    )

    assert result["fastpath"] is True
    assert result["company"] == "Notion"
