def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "ok"
    assert "llm" in data
    assert "email" in data
    assert data["llm"]["configured"] is False


def test_merge_applications(client):
    a = client.post(
        "/api/applications",
        json={"company": "Acme", "title": "Unknown", "status": "applied"},
    ).json()
    b = client.post(
        "/api/applications",
        json={"company": "Acme", "title": "SWE Intern", "status": "applied"},
    ).json()
    r = client.post(
        "/api/applications/merge",
        json={"source_id": a["id"], "target_id": b["id"]},
    )
    assert r.status_code == 200
    assert r.json()["title"] == "SWE Intern"
    assert len(client.get("/api/applications").json()) == 1
    detail = client.get(f"/api/applications/{b['id']}").json()
    assert "related_emails" in detail


def test_application_crud_and_timeline(client):
    # Create
    r = client.post(
        "/api/applications",
        json={"company": "Acme", "title": "SWE", "status": "applied"},
    )
    assert r.status_code == 201
    app_id = r.json()["id"]
    assert r.json()["status"] == "applied"

    # List
    assert len(client.get("/api/applications").json()) == 1

    # Detail includes the creation event
    detail = client.get(f"/api/applications/{app_id}").json()
    assert len(detail["events"]) == 1

    # Status change adds a timeline event
    r = client.patch(
        f"/api/applications/{app_id}",
        json={"status": "interview", "status_note": "scheduled"},
    )
    assert r.status_code == 200
    assert r.json()["status"] == "interview"
    assert len(r.json()["events"]) == 2

    # Search
    assert len(client.get("/api/applications?search=acme").json()) == 1
    assert len(client.get("/api/applications?search=nope").json()) == 0

    # Delete
    assert client.delete(f"/api/applications/{app_id}").status_code == 200
    assert len(client.get("/api/applications").json()) == 0


def test_get_missing_application_returns_404(client):
    assert client.get("/api/applications/9999").status_code == 404


def test_dismissed_follow_up_stays_hidden_until_app_changes(client):
    from datetime import datetime, timedelta

    from app.db import SessionLocal
    from app.models import Application, ApplicationStatus

    db = SessionLocal()
    try:
        app = Application(company="Acme", title="Dev", status=ApplicationStatus.applied)
        db.add(app)
        db.commit()
        app.updated_at = datetime.utcnow() - timedelta(days=30)
        db.commit()
        app_id = app.id
    finally:
        db.close()

    assert [a["id"] for a in client.get("/api/applications/reminders").json()] == [app_id]
    assert client.post(f"/api/applications/{app_id}/dismiss-follow-up").status_code == 200
    assert client.get("/api/applications/reminders").json() == []


def test_patch_rejects_null_or_blank_required_fields(client):
    app_id = client.post(
        "/api/applications",
        json={"company": "Acme", "title": "SWE", "location": "NYC"},
    ).json()["id"]

    for body in (
        {"company": None},
        {"title": None},
        {"status": None},
        {"company": "   "},
        {"title": ""},
    ):
        r = client.patch(f"/api/applications/{app_id}", json=body)
        assert r.status_code == 422, body

    # Optional fields may still be cleared with an explicit null.
    r = client.patch(f"/api/applications/{app_id}", json={"location": None})
    assert r.status_code == 200
    assert r.json()["location"] is None
    assert r.json()["company"] == "Acme"


def test_search_treats_like_wildcards_literally(client):
    for company in ("100% Remote", "1000 Remote", "foo_bar", "fooXbar"):
        client.post("/api/applications", json={"company": company, "title": "SWE"})

    def search(term):
        r = client.get("/api/applications", params={"search": term})
        return sorted(a["company"] for a in r.json())

    assert search("100%") == ["100% Remote"]
    assert search("foo_bar") == ["foo_bar"]
    assert search("%") == ["100% Remote"]
    assert search("remote") == ["100% Remote", "1000 Remote"]


def test_list_applications_limit_offset(client):
    ids = [
        client.post(
            "/api/applications", json={"company": f"Co{i}", "title": "Dev"}
        ).json()["id"]
        for i in range(5)
    ]
    full = [a["id"] for a in client.get("/api/applications").json()]
    assert sorted(full) == sorted(ids)  # no limit -> everything, as before

    page1 = [a["id"] for a in client.get("/api/applications?limit=2").json()]
    page2 = [a["id"] for a in client.get("/api/applications?limit=2&offset=2").json()]
    page3 = [a["id"] for a in client.get("/api/applications?limit=2&offset=4").json()]
    assert page1 + page2 + page3 == full
    assert client.get("/api/applications?limit=0").status_code == 422
    assert client.get("/api/applications?offset=-1").status_code == 422


def test_related_emails_filters_by_company(client):
    from datetime import datetime

    from app.db import SessionLocal
    from app.models import EmailAccount, ProcessedEmail

    app = client.post(
        "/api/applications", json={"company": "AT&T Labs", "title": "Dev"}
    ).json()
    db = SessionLocal()
    try:
        acct = EmailAccount(name="a", imap_host="h", username="u")
        db.add(acct)
        db.flush()
        rows = [
            ("Your AT&T Labs interview", "jobs@att.com", True),
            ("Globex offer", "AT&T Labs <hr@att.com>", True),
            ("Unrelated newsletter", "news@example.com", True),
            ("AT&T Labs promo", "promo@att.com", False),
        ]
        for i, (subject, sender, job) in enumerate(rows):
            db.add(
                ProcessedEmail(
                    account_id=acct.id,
                    message_uid=str(i),
                    subject=subject,
                    sender=sender,
                    is_job_related=job,
                    created_at=datetime(2020, 1, 1),
                )
            )
        # Older matches beyond a 200-row window of unrelated mail still show up.
        for i in range(250):
            db.add(
                ProcessedEmail(
                    account_id=acct.id,
                    message_uid=f"n{i}",
                    subject=f"Noise {i}",
                    sender="x@example.com",
                    is_job_related=True,
                )
            )
        db.commit()
    finally:
        db.close()

    related = client.get(f"/api/applications/{app['id']}").json()["related_emails"]
    assert sorted(r["subject"] for r in related) == [
        "Globex offer",
        "Your AT&T Labs interview",
    ]
