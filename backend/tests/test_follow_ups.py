"""Per-stage follow-up windows, auto-ghosting, and the weekly digest."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import update

from app.db import SessionLocal
from app.models import (
    Application,
    ApplicationStatus,
    EventSource,
    StatusEvent,
    Suggestion,
    SuggestionKind,
    SuggestionStatus,
)
from app.services.follow_ups import auto_ghost_stale, build_digest, due_follow_ups

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)


def _ago(days: float) -> datetime:
    """Naive UTC, the way SQLite stores it."""
    return (NOW - timedelta(days=days)).replace(tzinfo=None)


def _add_app(
    db,
    status: ApplicationStatus,
    *,
    quiet_days: float,
    company: str = "Acme",
) -> Application:
    """An application whose creation, last update and only event are quiet_days old."""
    when = _ago(quiet_days)
    app = Application(
        company=company, title="SWE", status=status, created_at=when, updated_at=when
    )
    db.add(app)
    db.flush()
    db.add(
        StatusEvent(
            application_id=app.id,
            from_status=None,
            to_status=status,
            note="Application created",
            source=EventSource.manual,
            created_at=when,
        )
    )
    db.commit()
    return app


@pytest.fixture()
def db(client):
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


# ---------- Settings ----------
def test_follow_up_and_auto_ghost_defaults(client):
    data = client.get("/api/settings").json()
    assert data["follow_up_days_by_status"] == {}
    assert data["auto_ghost_enabled"] is False
    assert data["auto_ghost_days"] == 45


def test_per_stage_overrides_merge_and_clear(client):
    r = client.patch(
        "/api/settings",
        json={"follow_up_days_by_status": {"applied": 10, "interview": 5}},
    )
    assert r.status_code == 200
    assert r.json()["follow_up_days_by_status"] == {"applied": 10, "interview": 5}

    # Merged, and null clears a single stage.
    r = client.patch(
        "/api/settings",
        json={"follow_up_days_by_status": {"applied": None, "phone_screen": 7}},
    )
    assert r.json()["follow_up_days_by_status"] == {"interview": 5, "phone_screen": 7}


@pytest.mark.parametrize("days", [0, 366, -3])
def test_per_stage_days_out_of_range_rejected(client, days):
    r = client.patch(
        "/api/settings", json={"follow_up_days_by_status": {"applied": days}}
    )
    assert r.status_code == 422
    assert client.get("/api/settings").json()["follow_up_days_by_status"] == {}


def test_per_stage_rejects_statuses_without_follow_ups(client):
    r = client.patch(
        "/api/settings",
        json={
            "follow_up_days_by_status": {"offer": 10},
            "auto_ghost_enabled": True,
        },
    )
    assert r.status_code == 400
    data = client.get("/api/settings").json()
    assert data["follow_up_days_by_status"] == {}
    assert data["auto_ghost_enabled"] is False  # nothing half-saved


@pytest.mark.parametrize("days,status", [(0, 422), (366, 422), (1, 200), (365, 200)])
def test_auto_ghost_days_validation(client, days, status):
    r = client.patch("/api/settings", json={"auto_ghost_days": days})
    assert r.status_code == status
    if status == 200:
        assert r.json()["auto_ghost_days"] == days


def test_auto_ghost_toggle(client):
    r = client.patch(
        "/api/settings", json={"auto_ghost_enabled": True, "auto_ghost_days": 30}
    )
    assert r.json()["auto_ghost_enabled"] is True
    assert r.json()["auto_ghost_days"] == 30


# ---------- Thresholds ----------
def test_stage_threshold_overrides_fallback(client, db):
    applied = _add_app(db, ApplicationStatus.applied, quiet_days=8, company="A")
    interview = _add_app(db, ApplicationStatus.interview, quiet_days=8, company="B")
    client.patch(
        "/api/settings",
        json={"follow_up_days": 14, "follow_up_days_by_status": {"interview": 5}},
    )

    due = due_follow_ups(db, NOW)
    assert [(a.id, days, threshold) for a, days, threshold in due] == [
        (interview.id, 8, 5)
    ]

    # The fallback still applies to stages without an override.
    client.patch("/api/settings", json={"follow_up_days": 7})
    due = {a.id: (days, threshold) for a, days, threshold in due_follow_ups(db, NOW)}
    assert due == {applied.id: (8, 7), interview.id: (8, 5)}


def test_threshold_boundary_is_inclusive(client, db):
    app = _add_app(db, ApplicationStatus.applied, quiet_days=14)
    assert [a.id for a, _, _ in due_follow_ups(db, NOW)] == [app.id]
    assert due_follow_ups(db, NOW - timedelta(seconds=1)) == []


def test_reminders_endpoint_includes_days_and_threshold(client):
    db = SessionLocal()
    try:
        app = Application(company="Acme", title="Dev", status=ApplicationStatus.applied)
        db.add(app)
        db.commit()
        app.updated_at = datetime.utcnow() - timedelta(days=12, hours=1)
        db.commit()
        app_id = app.id
    finally:
        db.close()
    client.patch("/api/settings", json={"follow_up_days_by_status": {"applied": 10}})

    [row] = client.get("/api/applications/reminders").json()
    assert row["id"] == app_id
    assert row["company"] == "Acme"  # existing fields unchanged
    assert row["days_waiting"] == 12
    assert row["threshold_days"] == 10


# ---------- Auto-ghosting ----------
def _events(db, app_id: int) -> list[StatusEvent]:
    db.expire_all()
    return db.get(Application, app_id).events


def test_auto_ghost_marks_silent_in_progress_rows(client, db):
    stale = {
        status: _add_app(db, status, quiet_days=46, company=status.value)
        for status in (
            ApplicationStatus.applied,
            ApplicationStatus.online_assessment,
            ApplicationStatus.phone_screen,
            ApplicationStatus.interview,
        )
    }
    fresh = _add_app(db, ApplicationStatus.applied, quiet_days=10, company="Fresh")

    ghosted = auto_ghost_stale(db, now=NOW, days=45)

    assert sorted(ghosted) == sorted(a.id for a in stale.values())
    db.expire_all()
    assert db.get(Application, fresh.id).status == ApplicationStatus.applied
    for status, app in stale.items():
        assert db.get(Application, app.id).status == ApplicationStatus.ghosted
        newest = _events(db, app.id)[0]
        assert newest.source == EventSource.system
        assert newest.from_status == status
        assert newest.to_status == ApplicationStatus.ghosted
        assert "45 days" in newest.note


def test_auto_ghost_never_touches_closed_or_other_statuses(client, db):
    untouched = [
        _add_app(db, status, quiet_days=400, company=status.value)
        for status in (
            ApplicationStatus.saved,
            ApplicationStatus.offer,
            ApplicationStatus.rejected,
            ApplicationStatus.ghosted,
            ApplicationStatus.accepted,
        )
    ]
    before = {a.id: (a.status, len(_events(db, a.id))) for a in untouched}

    assert auto_ghost_stale(db, now=NOW, days=1) == []

    db.expire_all()
    for app in untouched:
        row = db.get(Application, app.id)
        assert (row.status, len(row.events)) == before[app.id]


def test_recent_event_or_email_counts_as_activity(client, db):
    with_event = _add_app(db, ApplicationStatus.applied, quiet_days=90, company="E")
    db.add(
        StatusEvent(
            application_id=with_event.id,
            from_status=ApplicationStatus.applied,
            to_status=ApplicationStatus.applied,
            note="Recruiter replied",
            source=EventSource.email,
            created_at=_ago(3),
        )
    )
    with_email = _add_app(db, ApplicationStatus.applied, quiet_days=90, company="M")
    db.add(
        Suggestion(
            application_id=with_email.id,
            kind=SuggestionKind.note,
            status=SuggestionStatus.rejected,
            email_date=_ago(3),
            created_at=_ago(3),
        )
    )
    # An old email synced recently is still old news.
    old_email = _add_app(db, ApplicationStatus.applied, quiet_days=90, company="O")
    db.add(
        Suggestion(
            application_id=old_email.id,
            kind=SuggestionKind.note,
            status=SuggestionStatus.rejected,
            email_date=_ago(80),
            created_at=_ago(1),
        )
    )
    db.commit()

    assert auto_ghost_stale(db, now=NOW, days=45) == [old_email.id]


def test_recent_date_applied_counts_as_activity(client, db):
    app = _add_app(db, ApplicationStatus.applied, quiet_days=90)
    app.date_applied = _ago(5)
    db.commit()
    assert auto_ghost_stale(db, now=NOW, days=45) == []


def test_auto_ghost_skips_dismissed_follow_up(client, db):
    app = _add_app(db, ApplicationStatus.applied, quiet_days=60)
    assert client.post(f"/api/applications/{app.id}/dismiss-follow-up").status_code == 200
    db.expire_all()

    assert auto_ghost_stale(db, now=NOW, days=45) == []


def test_auto_ghost_undo_via_normal_edit(client, db):
    app = _add_app(db, ApplicationStatus.interview, quiet_days=60)
    assert auto_ghost_stale(db, now=NOW, days=45) == [app.id]

    r = client.patch(
        f"/api/applications/{app.id}",
        json={"status": "interview", "status_note": "Still talking to them"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "interview"
    reopen, auto = body["events"][0], body["events"][1]
    assert (reopen["from_status"], reopen["to_status"]) == ("ghosted", "interview")
    assert reopen["source"] == "manual"
    assert (auto["from_status"], auto["to_status"]) == ("interview", "ghosted")
    assert auto["source"] == "system"

    # The reopening is fresh activity, so the next run leaves it alone.
    assert auto_ghost_stale(db, days=45) == []


def test_auto_ghost_job_respects_enabled_flag(client, db):
    from app.services import follow_ups

    app = _add_app(db, ApplicationStatus.applied, quiet_days=400)

    follow_ups.run_auto_ghost_job()
    db.expire_all()
    assert db.get(Application, app.id).status == ApplicationStatus.applied

    client.patch("/api/settings", json={"auto_ghost_enabled": True})
    follow_ups.run_auto_ghost_job()
    db.expire_all()
    assert db.get(Application, app.id).status == ApplicationStatus.ghosted


# ---------- Digest ----------
def _transition(db, app, frm, to, days_ago, source=EventSource.manual):
    db.add(
        StatusEvent(
            application_id=app.id,
            from_status=frm,
            to_status=to,
            source=source,
            created_at=_ago(days_ago),
        )
    )
    app.status = to


def test_digest_counts(client, db):
    s = ApplicationStatus
    a = _add_app(db, s.applied, quiet_days=2, company="NewCo")  # new this week
    b = _add_app(db, s.applied, quiet_days=30, company="OaCo")
    c = _add_app(db, s.applied, quiet_days=30, company="LoopCo")
    d = _add_app(db, s.applied, quiet_days=60, company="QuietCo")
    old = _add_app(db, s.applied, quiet_days=30, company="OldNews")

    _transition(db, b, s.applied, s.online_assessment, 4)
    _transition(db, c, s.applied, s.phone_screen, 6)
    _transition(db, c, s.phone_screen, s.interview, 3)
    _transition(db, c, s.interview, s.offer, 1)
    _transition(db, d, s.applied, s.ghosted, 1, source=EventSource.system)
    _transition(db, old, s.applied, s.interview, 20)  # outside the window
    # Same-status notes and merges are not status changes.
    _transition(db, a, s.applied, s.applied, 1)
    db.add(Suggestion(kind=SuggestionKind.new_application, status=SuggestionStatus.pending))
    db.add(Suggestion(kind=SuggestionKind.note, status=SuggestionStatus.approved))
    db.commit()
    # Status edits above bumped updated_at to the real clock; put OldNews back.
    db.execute(update(Application).where(Application.id == old.id).values(updated_at=_ago(20)))
    db.commit()

    digest = build_digest(db, NOW)

    assert digest.period_end == NOW
    assert digest.period_start == NOW - timedelta(days=7)
    assert digest.new_applications == 1
    assert digest.status_changes == 5
    assert digest.online_assessments == 1
    assert digest.phone_screens == 1
    assert digest.interviews == 1
    assert digest.offers == 1
    assert digest.newly_ghosted == 1
    assert digest.pending_review == 1
    # Only "OldNews" is still in a follow-up stage and quiet past 14 days.
    assert digest.follow_ups_due == 1
    assert [ch.company for ch in digest.recent_changes] == [
        "QuietCo",
        "LoopCo",
        "LoopCo",
        "OaCo",
        "LoopCo",
    ]


def test_digest_endpoint_shape(client):
    client.post("/api/applications", json={"company": "Acme", "title": "SWE"})
    r = client.get("/api/digest")
    assert r.status_code == 200
    data = r.json()
    assert data["new_applications"] == 1
    for key in (
        "period_start",
        "period_end",
        "status_changes",
        "online_assessments",
        "phone_screens",
        "interviews",
        "offers",
        "newly_ghosted",
        "pending_review",
        "follow_ups_due",
        "recent_changes",
    ):
        assert key in data
