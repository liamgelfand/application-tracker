def _create(client, company, status, **extra):
    payload = {"company": company, "title": "Role", "status": status, **extra}
    return client.post("/api/applications", json=payload).json()


def test_analytics_rates(client):
    _create(client, "A", "applied")
    _create(client, "B", "interview")
    _create(client, "C", "rejected")
    _create(client, "D", "saved")  # not submitted

    data = client.get("/api/analytics").json()
    assert data["total"] == 4
    assert data["submitted"] == 3  # excludes the "saved" one
    # responded = interview + rejected = 2 of 3 submitted
    assert data["response_rate"] == round(100 * 2 / 3, 1)
    # advanced (phone_screen+) = interview = 1 of 3
    assert data["interview_rate"] == round(100 * 1 / 3, 1)
    assert data["status_counts"]["saved"] == 1
    assert len(data["over_time"]) == 8
    assert [step["stage"] for step in data["funnel"]] == [
        "submitted",
        "responded",
        "online_assessment",
        "interview",
        "offer",
    ]
    assert data["funnel"][0]["count"] == 3
    assert data["funnel"][3]["count"] == 1


def test_online_assessment_is_a_response_not_an_interview(client):
    _create(client, "A", "applied")
    _create(client, "B", "online_assessment")
    data = client.get("/api/analytics").json()
    assert data["status_counts"]["online_assessment"] == 1
    assert data["response_rate"] == 50.0
    assert data["oa_rate"] == 50.0
    assert data["interview_rate"] == 0.0


def test_phone_screen_is_not_an_interview(client):
    _create(client, "A", "applied")
    _create(client, "B", "phone_screen")
    data = client.get("/api/analytics").json()
    assert data["interview_rate"] == 0.0
    assert data["response_rate"] == 50.0


def test_assessment_mislabeled_as_interview_counts_as_oa(client):
    app = _create(client, "IBM", "applied")
    client.patch(
        f"/api/applications/{app['id']}",
        json={
            "status": "interview",
            "status_note": "IBM has invited you to complete a coding assessment",
        },
    )
    client.patch(f"/api/applications/{app['id']}", json={"status": "rejected"})

    data = client.get("/api/analytics").json()
    assert data["oa_rate"] == 100.0
    assert data["oa_count"] == 1
    assert data["interview_rate"] == 0.0
    assert data["interview_count"] == 0


def test_email_confirmation_labeled_interview_is_not_an_interview(client):
    app = _create(client, "Bending Spoons", "applied")
    client.patch(
        f"/api/applications/{app['id']}",
        json={
            "status": "interview",
            "status_note": "New application confirmation from Bending Spoons for a Graduate AI role.",
        },
    )
    # Source is manual for PATCH — simulate email by checking OA invite path instead:
    # a confirmation without live-interview language should not count when emailed.
    from app.db import SessionLocal
    from app.models import EventSource, StatusEvent

    db = SessionLocal()
    ev = (
        db.query(StatusEvent)
        .filter(StatusEvent.application_id == app["id"], StatusEvent.to_status != None)  # noqa: E711
        .order_by(StatusEvent.id.desc())
        .first()
    )
    ev.source = EventSource.email
    db.commit()
    db.close()

    client.patch(f"/api/applications/{app['id']}", json={"status": "rejected"})
    data = client.get("/api/analytics").json()
    assert data["interview_rate"] == 0.0
    assert data["interview_count"] == 0


def test_live_interview_invite_still_counts_as_interview(client):
    app = _create(client, "Wolverine", "applied")
    client.patch(
        f"/api/applications/{app['id']}",
        json={
            "status": "interview",
            "status_note": "Wolverine has scheduled an interview for the role",
        },
    )
    client.patch(f"/api/applications/{app['id']}", json={"status": "rejected"})

    data = client.get("/api/analytics").json()
    assert data["interview_rate"] == 100.0
    assert data["interview_count"] == 1


def test_interview_then_rejected_still_counts_as_interview(client):
    app = _create(client, "Acme", "interview")
    client.patch(f"/api/applications/{app['id']}", json={"status": "rejected"})

    data = client.get("/api/analytics").json()
    assert data["submitted"] == 1
    assert data["status_counts"]["rejected"] == 1
    assert data["status_counts"]["interview"] == 0
    assert data["response_rate"] == 100.0
    assert data["interview_rate"] == 100.0
    assert data["interview_count"] == 1
    assert data["offer_rate"] == 0.0
    assert data["rejection_by_stage"] == [
        {"stage": "applied", "count": 0},
        {"stage": "online_assessment", "count": 0},
        {"stage": "phone_screen", "count": 0},
        {"stage": "interview", "count": 1},
        {"stage": "offer", "count": 0},
    ]


def test_offer_then_rejected_still_counts_as_offer(client):
    app = _create(client, "Globex", "offer")
    client.patch(f"/api/applications/{app['id']}", json={"status": "rejected"})

    data = client.get("/api/analytics").json()
    assert data["offer_rate"] == 100.0
    assert data["interview_rate"] == 100.0
    assert data["response_rate"] == 100.0


def test_ghosted_after_interview_still_counts_as_response(client):
    app = _create(client, "Initech", "applied")
    client.patch(f"/api/applications/{app['id']}", json={"status": "interview"})
    client.patch(f"/api/applications/{app['id']}", json={"status": "ghosted"})

    data = client.get("/api/analytics").json()
    assert data["ghost_rate"] == 100.0
    assert data["response_rate"] == 100.0
    assert data["interview_rate"] == 100.0


def test_analytics_groups_by_source_and_company(client):
    _create(client, "Acme", "interview", source="LinkedIn")
    _create(client, "Acme", "applied", source="LinkedIn")
    _create(client, "Globex", "rejected", source="Referral")

    data = client.get("/api/analytics").json()
    by_source = {row["source"]: row for row in data["by_source"]}
    assert by_source["LinkedIn"]["submitted"] == 2
    assert by_source["LinkedIn"]["interview_rate"] == 50.0
    assert by_source["Referral"]["submitted"] == 1

    by_company = {row["company"]: row for row in data["by_company"]}
    assert by_company["Acme"]["submitted"] == 2
    assert by_company["Acme"]["interviews"] == 1


def test_analytics_empty(client):
    data = client.get("/api/analytics").json()
    assert data["total"] == 0
    assert data["response_rate"] == 0.0
    assert data["avg_days_to_response"] is None
    assert data["avg_days_to_interview"] is None
    assert data["funnel"][0]["count"] == 0
    assert data["by_source"] == []
    assert data["by_company"] == []


def _set_event_times(app_id, offsets_days):
    """Rewrite an app's status-event timestamps, oldest first, to day offsets."""
    from datetime import datetime, timedelta

    from app.db import SessionLocal
    from app.models import Application, StatusEvent

    base = datetime(2026, 1, 1)
    db = SessionLocal()
    events = (
        db.query(StatusEvent)
        .filter(StatusEvent.application_id == app_id)
        .order_by(StatusEvent.id.asc())
        .all()
    )
    assert len(events) == len(offsets_days)
    for ev, offset in zip(events, offsets_days, strict=True):
        ev.created_at = base + timedelta(days=offset)
    db.get(Application, app_id).created_at = base
    db.commit()
    db.close()


def test_stage_funnel_uses_highest_stage_reached(client):
    # Reached interview via phone screen, then rejected.
    a = _create(client, "A", "applied")
    for status in ("phone_screen", "interview", "rejected"):
        client.patch(f"/api/applications/{a['id']}", json={"status": status})
    # Reached OA, then rejected.
    b = _create(client, "B", "applied")
    for status in ("online_assessment", "rejected"):
        client.patch(f"/api/applications/{b['id']}", json={"status": status})
    # Never heard back.
    _create(client, "C", "applied")
    # Accepted an offer.
    d = _create(client, "D", "offer")
    client.patch(f"/api/applications/{d['id']}", json={"status": "accepted"})
    _create(client, "E", "saved")  # not submitted

    data = client.get("/api/analytics").json()
    funnel = {step["stage"]: step for step in data["stage_funnel"]}
    assert [step["stage"] for step in data["stage_funnel"]] == [
        "applied",
        "online_assessment",
        "phone_screen",
        "interview",
        "offer",
        "accepted",
    ]
    assert {k: v["count"] for k, v in funnel.items()} == {
        "applied": 4,
        "online_assessment": 3,
        "phone_screen": 2,
        "interview": 2,
        "offer": 1,
        "accepted": 1,
    }
    assert funnel["applied"]["conversion"] is None
    assert funnel["applied"]["rate"] == 100.0
    assert funnel["online_assessment"]["conversion"] == 75.0
    assert funnel["phone_screen"]["conversion"] == round(100 * 2 / 3, 1)
    assert funnel["interview"]["conversion"] == 100.0
    assert funnel["offer"]["conversion"] == 50.0
    assert funnel["offer"]["rate"] == 25.0
    assert funnel["accepted"]["conversion"] == 100.0


def test_time_in_stage_from_event_timestamps(client):
    a = _create(client, "A", "applied")
    for status in ("phone_screen", "interview", "rejected"):
        client.patch(f"/api/applications/{a['id']}", json={"status": status})
    _set_event_times(a["id"], [0, 3, 10, 12])

    b = _create(client, "B", "applied")
    client.patch(f"/api/applications/{b['id']}", json={"status": "phone_screen"})
    _set_event_times(b["id"], [0, 5])

    data = client.get("/api/analytics").json()
    stages = {row["stage"]: row for row in data["time_in_stage"]}
    assert stages["applied"] == {
        "stage": "applied",
        "label": "Applied",
        "n": 2,
        "median_days": 4.0,
        "avg_days": 4.0,
    }
    # B is still in phone screen, so only A's completed stint counts.
    assert stages["phone_screen"]["n"] == 1
    assert stages["phone_screen"]["median_days"] == 7.0
    assert stages["interview"]["median_days"] == 2.0
    assert stages["offer"]["n"] == 0
    assert stages["offer"]["median_days"] is None
    assert data["median_days_to_response"] == 4.0
    assert data["avg_days_to_response"] == 4.0


def test_source_effectiveness_flags_low_samples(client):
    for i in range(5):
        _create(
            client,
            f"L{i}",
            "interview" if i < 2 else "applied",
            source="LinkedIn",
        )
    _create(client, "R", "offer", source="Referral")

    data = client.get("/api/analytics").json()
    assert data["source_min_sample"] == 5
    rows = data["source_effectiveness"]
    # Referral has better rates but n=1, so the adequate sample ranks first.
    assert [row["source"] for row in rows] == ["LinkedIn", "Referral"]
    assert rows[0]["submitted"] == 5
    assert rows[0]["low_sample"] is False
    assert rows[0]["interview_rate"] == 40.0
    assert rows[1]["low_sample"] is True
    assert rows[1]["offer_rate"] == 100.0
    by_source = {row["source"]: row for row in data["by_source"]}
    assert by_source["Referral"]["low_sample"] is True


def test_salary_insights(client):
    _create(client, "A", "applied", salary="$100k")
    _create(client, "B", "applied", salary="$120k-$140k")
    _create(client, "C", "applied", salary="$50/hr")
    _create(client, "D", "applied", salary="Competitive")
    _create(client, "E", "applied")

    salary = client.get("/api/analytics").json()["salary"]
    assert salary["parsed_count"] == 3
    assert salary["unparseable_count"] == 1
    assert salary["missing_count"] == 1
    assert salary["median"] == 104_000  # $50/hr annualized
    assert salary["min"] == 100_000
    assert salary["max"] == 130_000
    assert salary["distribution"] == [
        {"min": 100_000, "max": 125_000, "count": 2},
        {"min": 125_000, "max": 150_000, "count": 1},
    ]


def test_analytics_date_range_filter(client):
    from datetime import datetime, timedelta

    old = (datetime.now() - timedelta(days=200)).isoformat()
    _create(client, "Old", "interview", date_applied=old)
    _create(client, "New", "applied")

    everything = client.get("/api/analytics").json()
    assert everything["range"] == "all"
    assert everything["range_start"] is None
    assert everything["total"] == 2

    recent = client.get("/api/analytics?range=90d").json()
    assert recent["range"] == "90d"
    assert recent["range_start"] is not None
    assert recent["total"] == 1
    assert recent["interview_count"] == 0
    assert recent["stage_funnel"][0]["count"] == 1

    assert client.get("/api/analytics?range=365d").json()["total"] == 2
    assert client.get("/api/analytics?range=7d").status_code == 422


def test_analytics_new_fields_empty(client):
    data = client.get("/api/analytics?range=30d").json()
    assert data["total"] == 0
    assert [step["count"] for step in data["stage_funnel"]] == [0] * 6
    assert all(step["rate"] == 0.0 for step in data["stage_funnel"])
    assert all(row["n"] == 0 for row in data["time_in_stage"])
    assert data["median_days_to_response"] is None
    assert data["source_effectiveness"] == []
    assert data["salary"]["parsed_count"] == 0
    assert data["salary"]["median"] is None
    assert data["salary"]["distribution"] == []
