"""Interview CRUD, .ics downloads and the confirm-from-email flow."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from test_interview_ics import parse_calendar, unescape

from app.db import SessionLocal
from app.models import Interview, Suggestion, SuggestionKind, SuggestionStatus
from app.services.suggestion_service import apply_suggestion, build_interview_suggestion


def _app(client, company="Acme", title="SWE", **extra):
    r = client.post(
        "/api/applications",
        json={"company": company, "title": title, "status": "applied", **extra},
    )
    assert r.status_code == 201
    return r.json()


def _iso(delta: timedelta) -> str:
    return (datetime.now(timezone.utc) + delta).replace(microsecond=0).isoformat()


def _interview(client, app_id, when=None, **extra):
    payload = {"scheduled_at": when or _iso(timedelta(days=2)), **extra}
    r = client.post(f"/api/applications/{app_id}/interviews", json=payload)
    assert r.status_code == 201, r.text
    return r.json()


# ---------- CRUD ----------
def test_interview_crud(client):
    app = _app(client)
    created = _interview(
        client,
        app["id"],
        "2026-03-04T14:00:00-05:00",
        timezone="America/New_York",
        duration_minutes=45,
        kind="technical",
        location="HQ, Floor 2",
        video_link="https://acme.zoom.us/j/1",
        notes="Bring laptop",
    )
    assert created["application_id"] == app["id"]
    # Stored and returned as the same instant, in UTC.
    assert datetime.fromisoformat(created["scheduled_at"]) == datetime(
        2026, 3, 4, 19, 0, tzinfo=timezone.utc
    )
    assert created["timezone"] == "America/New_York"
    assert created["duration_minutes"] == 45

    got = client.get(f"/api/interviews/{created['id']}").json()
    assert got["notes"] == "Bring laptop"
    assert client.get(f"/api/applications/{app['id']}/interviews").json()[0]["id"] == got["id"]

    r = client.patch(
        f"/api/interviews/{created['id']}",
        json={"kind": "onsite", "notes": None, "location": "  "},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["kind"] == "onsite"
    assert body["notes"] is None and body["location"] is None  # nullable fields clear
    assert body["video_link"] == "https://acme.zoom.us/j/1"  # untouched
    assert body["duration_minutes"] == 45

    assert client.delete(f"/api/interviews/{created['id']}").status_code == 200
    assert client.get(f"/api/interviews/{created['id']}").status_code == 404
    assert client.delete(f"/api/interviews/{created['id']}").status_code == 404


def test_create_defaults(client):
    app = _app(client)
    made = _interview(client, app["id"], "2026-03-04T19:00:00Z")
    assert made["timezone"] == "UTC"
    assert made["duration_minutes"] == 60
    assert made["kind"] == "video"


def test_interview_validation(client):
    app = _app(client)
    url = f"/api/applications/{app['id']}/interviews"
    ok = "2026-03-04T19:00:00Z"
    bad = [
        {},
        {"scheduled_at": "2026-03-04T19:00:00"},  # no offset: refuse to guess a zone
        {"scheduled_at": "not a date"},
        {"scheduled_at": ok, "timezone": "Mars/Olympus"},
        {"scheduled_at": ok, "timezone": ""},
        {"scheduled_at": ok, "duration_minutes": 0},
        {"scheduled_at": ok, "duration_minutes": 1441},
        {"scheduled_at": ok, "kind": "party"},
        {"scheduled_at": ok, "video_link": "javascript:alert(1)"},
        {"scheduled_at": ok, "video_link": "https://a.com/x y"},
        {"scheduled_at": ok, "location": "x" * 256},
        {"scheduled_at": ok, "notes": "x" * 10001},
    ]
    for payload in bad:
        assert client.post(url, json=payload).status_code == 422, payload
    assert client.post("/api/applications/999/interviews", json={"scheduled_at": ok}).status_code == 404
    assert client.get("/api/applications/999/interviews").status_code == 404


def test_patch_rejects_null_for_required_fields(client):
    app = _app(client)
    made = _interview(client, app["id"])
    url = f"/api/interviews/{made['id']}"
    for field in ("scheduled_at", "timezone", "duration_minutes", "kind"):
        assert client.patch(url, json={field: None}).status_code == 422, field
    assert client.patch(url, json={"scheduled_at": "2026-03-04T19:00:00"}).status_code == 422
    assert client.patch(url, json={"timezone": "Nope/Zone"}).status_code == 422
    assert client.patch(url, json={"video_link": "ftp://x"}).status_code == 422
    assert client.patch("/api/interviews/999", json={"notes": "x"}).status_code == 404
    # Nothing was changed by the rejected requests.
    assert client.get(url).json()["kind"] == "video"


def test_patch_moves_the_instant(client):
    app = _app(client)
    made = _interview(client, app["id"], "2026-03-04T19:00:00Z")
    r = client.patch(
        f"/api/interviews/{made['id']}",
        json={"scheduled_at": "2026-03-09T14:00:00-04:00", "timezone": "America/New_York"},
    )
    assert datetime.fromisoformat(r.json()["scheduled_at"]) == datetime(
        2026, 3, 9, 18, 0, tzinfo=timezone.utc
    )


def test_deleting_application_removes_its_interviews(client):
    app = _app(client)
    made = _interview(client, app["id"])
    assert client.delete(f"/api/applications/{app['id']}").status_code == 200
    assert client.get(f"/api/interviews/{made['id']}").status_code == 404


def test_merge_moves_interviews(client):
    source, target = _app(client, title="A"), _app(client, title="B")
    made = _interview(client, source["id"])
    r = client.post(
        "/api/applications/merge", json={"source_id": source["id"], "target_id": target["id"]}
    )
    assert r.status_code == 200
    moved = client.get(f"/api/interviews/{made['id']}")
    assert moved.status_code == 200
    assert moved.json()["application_id"] == target["id"]


# ---------- Lists ----------
def test_upcoming_list_excludes_past_and_is_sorted(client):
    app = _app(client, company="Acme", title="SWE")
    later = _interview(client, app["id"], _iso(timedelta(days=5)))
    soon = _interview(client, app["id"], _iso(timedelta(days=1)))
    _interview(client, app["id"], _iso(timedelta(days=-3)))
    # Started 10 minutes ago, runs 60: still upcoming-ish (not finished).
    running = _interview(client, app["id"], _iso(timedelta(minutes=-10)))

    rows = client.get("/api/interviews", params={"upcoming": True}).json()
    assert [r["id"] for r in rows] == [running["id"], soon["id"], later["id"]]
    assert rows[0]["company"] == "Acme" and rows[0]["title"] == "SWE"

    assert len(client.get("/api/interviews").json()) == 4
    assert len(client.get("/api/interviews", params={"upcoming": True, "limit": 1}).json()) == 1
    assert client.get("/api/interviews", params={"limit": 0}).status_code == 422


# ---------- .ics ----------
def test_single_interview_download(client):
    app = _app(client, company="Smith, Jones", title="SWE; II")
    made = _interview(
        client,
        app["id"],
        "2026-03-09T14:00:00-04:00",
        timezone="America/New_York",
        video_link="https://acme.zoom.us/j/1",
        notes="Line one\nLine two",
    )
    r = client.get(f"/api/interviews/{made['id']}/ics")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/calendar")
    assert f"interview-{made['id']}.ics" in r.headers["content-disposition"]
    (event,) = parse_calendar(r.text)
    assert event["UID"] == f"interview-{made['id']}@apptracker.local"
    assert event["DTSTART"] == "20260309T180000Z"
    assert event["DTEND"] == "20260309T190000Z"
    assert "Smith\\, Jones" in event["SUMMARY"]
    assert "14:00 EDT" in unescape(event["DESCRIPTION"])
    assert event["VALARM"]["TRIGGER"] == "-PT30M"
    assert client.get("/api/interviews/999/ics").status_code == 404


def test_calendar_feed_has_only_upcoming(client):
    app = _app(client)
    soon = _interview(client, app["id"], _iso(timedelta(days=1)))
    later = _interview(client, app["id"], _iso(timedelta(days=9)))
    past = _interview(client, app["id"], _iso(timedelta(days=-9)))

    r = client.get("/api/interviews/calendar.ics")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/calendar")
    assert "attachment" in r.headers["content-disposition"]
    uids = [e["UID"] for e in parse_calendar(r.text)]
    assert uids == [f"interview-{i['id']}@apptracker.local" for i in (soon, later)]
    assert f"interview-{past['id']}@apptracker.local" not in uids


def test_empty_calendar_feed_is_valid(client):
    r = client.get("/api/interviews/calendar.ics")
    assert r.status_code == 200
    assert parse_calendar(r.text) == []


def test_dst_instants_survive_a_roundtrip_through_the_api(client):
    app = _app(client)
    # 14:00 New York either side of the 2026-03-08 change: 19:00Z then 18:00Z.
    winter = _interview(client, app["id"], "2026-03-07T14:00:00-05:00", timezone="America/New_York")
    summer = _interview(client, app["id"], "2026-03-09T14:00:00-04:00", timezone="America/New_York")
    starts = {
        e["UID"]: e["DTSTART"]
        for e in parse_calendar(
            client.get(f"/api/interviews/{winter['id']}/ics").text
            + ""
        )
    }
    assert starts[f"interview-{winter['id']}@apptracker.local"] == "20260307T190000Z"
    (event,) = parse_calendar(client.get(f"/api/interviews/{summer['id']}/ics").text)
    assert event["DTSTART"] == "20260309T180000Z"


# ---------- Email suggestions ----------
def _suggest(app_id=None, body=None, subject="Interview with Acme", **analysis):
    """Build and store an interview_time suggestion the way the poller does."""
    body = body or (
        "Hi Liam, we'd like to schedule a video interview. Are you free on "
        "Tuesday, March 10, 2026 at 2:00 PM ET or March 11 at 10:00 AM - 11:00 AM PT? "
        "Join at https://acme.zoom.us/j/555."
    )
    analysis = {
        "is_job_related": True,
        "company": "Acme",
        "title": "SWE",
        "suggested_status": "interview",
        "confidence": 90,
        **analysis,
    }
    db = SessionLocal()
    try:
        suggestion = build_interview_suggestion(
            db,
            analysis,
            sender="Recruiter <jobs@acme.com>",
            subject=subject,
            body=body,
            email_date=datetime(2026, 3, 2, 12, 0),
            application_id=app_id,
        )
        assert suggestion is not None
        db.add(suggestion)
        db.commit()
        return suggestion.id
    finally:
        db.close()


def test_interview_suggestion_lists_proposals(client):
    app = _app(client)
    sid = _suggest(app["id"])
    (row,) = client.get("/api/suggestions").json()
    assert row["id"] == sid and row["kind"] == "interview_time"
    assert row["application_id"] == app["id"]
    first, second = row["proposed_interviews"]
    assert first["local"] == "2026-03-10T14:00:00"
    assert first["timezone"] == "America/New_York"
    assert datetime.fromisoformat(first["scheduled_at"]) == datetime(
        2026, 3, 10, 18, 0, tzinfo=timezone.utc
    )  # EDT: the 8th of March has passed
    assert first["video_link"] == "https://acme.zoom.us/j/555"
    assert first["kind"] == "video"
    assert second["duration_minutes"] == 60 and second["timezone"] == "America/Los_Angeles"
    # Extracting never creates an interview.
    assert client.get("/api/interviews").json() == []


def test_suggestion_matches_existing_application_by_company(client):
    app = _app(client, company="Acme", title="SWE")
    _suggest(app_id=None)
    (row,) = client.get("/api/suggestions").json()
    assert row["application_id"] == app["id"]


def test_not_every_email_yields_a_suggestion(client):
    db = SessionLocal()
    try:
        def build(body, **analysis):
            return build_interview_suggestion(
                db,
                {"is_job_related": True, "suggested_status": "interview", **analysis},
                sender="a@acme.com",
                subject="Hello",
                body=body,
            )

        assert build("We would like to schedule a call. No times yet.") is None
        assert build("Your assessment is due March 4, 2026 at 11:59 PM ET, interview next") is not None
        assert build(
            "Please schedule your interview for March 4, 2026 at 2pm ET",
            suggested_status="offer",
        ) is None
        assert build(
            "Please schedule your interview for March 4, 2026 at 2pm ET",
            suggested_status="rejected",
        ) is None
        assert build(
            "Please schedule your interview for March 4, 2026 at 2pm ET",
            is_job_related=False,
        ) is None
        assert build("Your order ships March 4, 2026 at 2pm ET") is None
    finally:
        db.close()


def test_interview_suggestion_is_never_applied_automatically(client):
    app = _app(client)
    sid = _suggest(app["id"])

    db = SessionLocal()
    try:
        suggestion = db.get(Suggestion, sid)
        assert apply_suggestion(db, suggestion) is None  # what auto-apply calls
        db.refresh(suggestion)
        assert suggestion.status == SuggestionStatus.pending
        assert suggestion.kind == SuggestionKind.interview_time
        assert db.query(Interview).count() == 0
    finally:
        db.close()

    r = client.post(f"/api/suggestions/{sid}/approve")
    assert r.status_code == 400
    assert client.post("/api/suggestions/bulk-approve", json={"ids": [sid]}).json()[
        "message"
    ] == "Approved 0 suggestion(s)"
    assert client.get("/api/interviews").json() == []
    assert client.get("/api/suggestions").json()[0]["status"] == "pending"


def test_confirm_creates_interview_and_resolves_suggestion(client):
    app = _app(client)
    sid = _suggest(app["id"])
    r = client.post(
        f"/api/suggestions/{sid}/confirm-interview",
        json={
            "scheduled_at": "2026-03-10T14:00:00-04:00",
            "timezone": "America/New_York",
            "kind": "video",
            "video_link": "https://acme.zoom.us/j/555",
        },
    )
    assert r.status_code == 200, r.text
    made = r.json()
    assert made["application_id"] == app["id"]
    assert client.get(f"/api/applications/{app['id']}/interviews").json()[0]["id"] == made["id"]
    assert client.get("/api/suggestions").json() == []  # no longer pending
    again = client.post(
        f"/api/suggestions/{sid}/confirm-interview",
        json={"scheduled_at": "2026-03-10T14:00:00-04:00"},
    )
    assert again.status_code == 409
    assert len(client.get("/api/interviews").json()) == 1


def test_confirm_needs_an_application_when_unmatched(client):
    sid = _suggest(None, company="Nowhere Inc", title="Ghost")
    payload = {"scheduled_at": "2026-03-10T14:00:00-04:00", "timezone": "America/New_York"}
    url = f"/api/suggestions/{sid}/confirm-interview"
    assert client.post(url, json=payload).status_code == 422
    assert client.post(url, json={**payload, "application_id": 999}).status_code == 404
    assert client.get("/api/interviews").json() == []

    app = _app(client, company="Nowhere Inc", title="Ghost")
    r = client.post(url, json={**payload, "application_id": app["id"]})
    assert r.status_code == 200
    assert r.json()["application_id"] == app["id"]


def test_confirm_validates_like_create(client):
    app = _app(client)
    sid = _suggest(app["id"])
    url = f"/api/suggestions/{sid}/confirm-interview"
    assert client.post(url, json={"scheduled_at": "2026-03-10T14:00:00"}).status_code == 422
    assert client.post(url, json={}).status_code == 422
    assert client.get("/api/suggestions").json()[0]["id"] == sid  # still pending


def test_confirm_only_for_interview_suggestions(client):
    app = _app(client)
    db = SessionLocal()
    try:
        note = Suggestion(
            application_id=app["id"], kind=SuggestionKind.note, summary="hi", payload="{}"
        )
        db.add(note)
        db.commit()
        note_id = note.id
    finally:
        db.close()
    r = client.post(
        f"/api/suggestions/{note_id}/confirm-interview",
        json={"scheduled_at": "2026-03-10T14:00:00Z"},
    )
    assert r.status_code == 400
    r = client.post("/api/suggestions/999/confirm-interview", json={"scheduled_at": "2026-03-10T14:00:00Z"})
    assert r.status_code == 404


def test_dismissing_an_interview_suggestion(client):
    app = _app(client)
    sid = _suggest(app["id"])
    assert client.post(f"/api/suggestions/{sid}/reject").status_code == 200
    assert client.get("/api/suggestions").json() == []
    assert client.get("/api/interviews").json() == []
