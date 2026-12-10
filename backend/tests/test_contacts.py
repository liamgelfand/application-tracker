"""Contacts CRUD, links, auto-suggest and follow-up email drafts."""

from __future__ import annotations

import pytest

from app.db import SessionLocal
from app.models import Suggestion, SuggestionKind
from app.services import follow_up_draft
from app.services.llm.service import LLMError


def _app(client, company="Acme", title="SWE", **extra):
    r = client.post(
        "/api/applications",
        json={"company": company, "title": title, "status": "applied", **extra},
    )
    assert r.status_code == 201
    return r.json()


def _contact(client, **extra):
    payload = {"name": "Jane Doe", "email": "jane@acme.com", **extra}
    r = client.post("/api/contacts", json=payload)
    assert r.status_code == 201, r.text
    return r.json()


def test_contact_crud(client):
    c = _contact(client, phone="555", company="Acme", role="Recruiter")
    assert c["application_count"] == 0

    r = client.patch(f"/api/contacts/{c['id']}", json={"role": "Lead", "phone": None})
    assert r.status_code == 200
    assert r.json()["role"] == "Lead"
    assert r.json()["phone"] is None
    assert r.json()["email"] == "jane@acme.com"  # untouched

    assert client.get(f"/api/contacts/{c['id']}").json()["name"] == "Jane Doe"
    assert client.delete(f"/api/contacts/{c['id']}").status_code == 200
    assert client.get(f"/api/contacts/{c['id']}").status_code == 404


def test_contact_validation(client):
    bad = [
        {"name": "  "},
        {"name": "X", "email": "not-an-email"},
        {"name": "X", "linkedin": "javascript:alert(1)"},
        {"name": "X", "phone": "9" * 65},
    ]
    for payload in bad:
        assert client.post("/api/contacts", json=payload).status_code == 422, payload

    c = _contact(client)
    assert client.patch(f"/api/contacts/{c['id']}", json={"name": None}).status_code == 422
    assert client.patch(f"/api/contacts/{c['id']}", json={"name": " "}).status_code == 422
    assert client.patch(f"/api/contacts/{c['id']}", json={"email": "bad"}).status_code == 422


def test_contact_normalisation_and_duplicate_email(client):
    c = _contact(client, email="  Jane@Acme.COM ", phone=" ", linkedin="https://linkedin.com/in/j")
    assert c["email"] == "jane@acme.com"
    assert c["phone"] is None
    r = client.post("/api/contacts", json={"name": "Other", "email": "JANE@acme.com"})
    assert r.status_code == 409
    other = _contact(client, name="Bob", email="bob@acme.com")
    r = client.patch(f"/api/contacts/{other['id']}", json={"email": "jane@acme.com"})
    assert r.status_code == 409
    # Patching to its own email is fine.
    r = client.patch(f"/api/contacts/{other['id']}", json={"email": "bob@acme.com"})
    assert r.status_code == 200


def test_list_pagination_and_search_escapes_like(client):
    for name in ["Ann", "Bob", "Cy", "100%_Sure"]:
        client.post("/api/contacts", json={"name": name})

    page = client.get("/api/contacts", params={"limit": 2}).json()
    assert page["total"] == 4
    assert [c["name"] for c in page["items"]] == ["100%_Sure", "Ann"]
    page2 = client.get("/api/contacts", params={"limit": 2, "offset": 2}).json()
    assert [c["name"] for c in page2["items"]] == ["Bob", "Cy"]

    hits = client.get("/api/contacts", params={"search": "%"}).json()
    assert [c["name"] for c in hits["items"]] == ["100%_Sure"]
    assert client.get("/api/contacts", params={"search": "_"}).json()["total"] == 1
    assert client.get("/api/contacts", params={"search": "BO"}).json()["total"] == 1
    assert client.get("/api/contacts", params={"limit": 0}).status_code == 422
    assert client.get("/api/contacts", params={"limit": 500}).status_code == 422


def test_link_unlink_and_application_panel(client):
    app = _app(client)
    c = _contact(client)

    r = client.post(
        f"/api/contacts/{c['id']}/applications",
        json={"application_id": app["id"], "relationship": "hiring manager"},
    )
    assert r.status_code == 200
    assert r.json()["applications"][0]["relationship"] == "hiring manager"

    # Re-linking relabels instead of duplicating.
    r = client.post(
        f"/api/contacts/{c['id']}/applications",
        json={"application_id": app["id"], "relationship": "referral"},
    )
    assert [a["relationship"] for a in r.json()["applications"]] == ["referral"]

    panel = client.get(f"/api/applications/{app['id']}/contacts").json()
    assert panel[0]["contact"]["id"] == c["id"]
    assert panel[0]["contact"]["application_count"] == 1
    assert panel[0]["relationship"] == "referral"

    r = client.patch(
        f"/api/contacts/{c['id']}/applications/{app['id']}", json={"relationship": "recruiter"}
    )
    assert r.json()["applications"][0]["relationship"] == "recruiter"

    r = client.delete(f"/api/contacts/{c['id']}/applications/{app['id']}")
    assert r.status_code == 200
    assert r.json()["applications"] == []
    # Idempotent, and the contact survives.
    assert client.delete(f"/api/contacts/{c['id']}/applications/{app['id']}").status_code == 200
    assert client.get(f"/api/contacts/{c['id']}").status_code == 200


def test_link_errors(client):
    app = _app(client)
    c = _contact(client)
    url = f"/api/contacts/{c['id']}/applications"
    assert client.post(url, json={"application_id": 9999}).status_code == 404
    missing = client.post("/api/contacts/9999/applications", json={"application_id": app["id"]})
    assert missing.status_code == 404
    blank = client.post(url, json={"application_id": app["id"], "relationship": " "})
    assert blank.status_code == 422
    assert client.patch(f"{url}/{app['id']}", json={"relationship": "x"}).status_code == 404
    assert client.get("/api/applications/9999/contacts").status_code == 404


def test_deleting_application_or_contact_removes_links(client):
    app = _app(client)
    c = _contact(client)
    client.post(f"/api/contacts/{c['id']}/applications", json={"application_id": app["id"]})

    client.delete(f"/api/applications/{app['id']}")
    assert client.get(f"/api/contacts/{c['id']}").json()["applications"] == []

    app2 = _app(client, company="Beta")
    client.post(f"/api/contacts/{c['id']}/applications", json={"application_id": app2["id"]})
    client.delete(f"/api/contacts/{c['id']}")
    assert client.get(f"/api/applications/{app2['id']}/contacts").json() == []


def test_merge_moves_contact_links(client):
    source = _app(client, title="Unknown")
    target = _app(client, title="SWE Intern")
    both = _contact(client, email="both@acme.com", name="Both")
    only_source = _contact(client, email="src@acme.com", name="Src")
    for c in (both, only_source):
        client.post(
            f"/api/contacts/{c['id']}/applications",
            json={"application_id": source["id"], "relationship": "referral"},
        )
    client.post(
        f"/api/contacts/{both['id']}/applications",
        json={"application_id": target["id"], "relationship": "recruiter"},
    )

    r = client.post(
        "/api/applications/merge", json={"source_id": source["id"], "target_id": target["id"]}
    )
    assert r.status_code == 200
    panel = {
        p["contact"]["name"]: p["relationship"]
        for p in client.get(f"/api/applications/{target['id']}/contacts").json()
    }
    assert panel == {"Both": "recruiter", "Src": "referral"}
    assert client.get(f"/api/contacts/{only_source['id']}").json()["application_count"] == 1


def _add_email_suggestion(app_id, sender):
    with SessionLocal() as db:
        db.add(
            Suggestion(
                application_id=app_id,
                kind=SuggestionKind.note,
                email_sender=sender,
                email_subject="Hello",
            )
        )
        db.commit()


def test_suggestions_preview_and_confirm(client):
    app = _app(client, contact_email="Pat Lee <pat@acme.com>")
    other = _app(client, company="Beta")
    _add_email_suggestion(app["id"], '"Pat Lee" <pat@acme.com>')
    _add_email_suggestion(other["id"], "Pat Lee <pat@acme.com>")
    _add_email_suggestion(other["id"], "Acme Careers <no-reply@acme.com>")
    _add_email_suggestion(other["id"], "garbage")

    preview = client.get("/api/contacts/suggestions").json()
    assert len(preview) == 1
    s = preview[0]
    assert s["email"] == "pat@acme.com"
    assert s["name"] == "Pat Lee"
    assert s["application_ids"] == sorted([app["id"], other["id"]])
    assert s["existing_contact_id"] is None
    # Preview alone creates nothing.
    assert client.get("/api/contacts").json()["total"] == 0

    r = client.post(
        "/api/contacts/suggestions/confirm",
        json={
            "items": [
                {
                    "email": s["email"],
                    "name": s["name"],
                    "company": s["company"],
                    "relationship": "recruiter",
                    "application_ids": [app["id"]],
                }
            ]
        },
    )
    assert r.json() == {"created": 1, "linked": 1}
    contacts = client.get("/api/contacts").json()["items"]
    assert [c["application_count"] for c in contacts] == [1]

    # What is left to suggest: the same person on the other application.
    again = client.get("/api/contacts/suggestions").json()
    assert again[0]["application_ids"] == [other["id"]]
    assert again[0]["existing_contact_id"] == contacts[0]["id"]

    r = client.post(
        "/api/contacts/suggestions/confirm",
        json={
            "items": [
                {
                    "email": "PAT@acme.com",
                    "name": "Pat Lee",
                    "application_ids": [app["id"], other["id"]],
                }
            ]
        },
    )
    assert r.json() == {"created": 0, "linked": 1}
    assert client.get("/api/contacts/suggestions").json() == []


def test_suggestions_confirm_validation(client):
    app = _app(client)
    url = "/api/contacts/suggestions/confirm"
    assert client.post(url, json={"items": []}).status_code == 422
    item = {"email": "x@y.com", "name": "X", "application_ids": [app["id"]]}
    assert client.post(url, json={"items": [{**item, "email": "bad"}]}).status_code == 422
    assert client.post(url, json={"items": [{**item, "application_ids": []}]}).status_code == 422
    unknown = client.post(url, json={"items": [{**item, "application_ids": [9999]}]})
    assert unknown.status_code == 404
    assert client.get("/api/contacts").json()["total"] == 0


# ---------- follow-up drafts ----------
def test_draft_uses_template_without_llm(client):
    app = _app(client, contact_email="jobs@acme.com", date_applied="2026-11-03T00:00:00")
    c = _contact(client)

    r = client.post(f"/api/applications/{app['id']}/follow-up-draft", json={"contact_id": c["id"]})
    assert r.status_code == 200
    d = r.json()
    assert d["source"] == "template"
    assert d["to"] == "jane@acme.com"
    assert "SWE" in d["subject"] and "Acme" in d["subject"]
    assert d["body"].startswith("Hi Jane,")
    assert "November 3" in d["body"]
    assert d["note"]

    # No contact: falls back to the application's contact_email and a neutral greeting.
    d = client.post(f"/api/applications/{app['id']}/follow-up-draft").json()
    assert d["to"] == "jobs@acme.com"
    assert d["body"].startswith("Hello,")


def test_draft_errors(client):
    app = _app(client)
    assert client.post("/api/applications/9999/follow-up-draft").status_code == 404
    r = client.post(f"/api/applications/{app['id']}/follow-up-draft", json={"contact_id": 9999})
    assert r.status_code == 404


def test_draft_uses_llm_when_available(client, monkeypatch):
    app = _app(client)
    seen = {}

    def fake(db, messages, *, temperature=0.0):
        seen["prompt"] = messages[-1]["content"]
        return {"subject": "Checking in\nnow", "body": "Hello there"}

    monkeypatch.setattr(follow_up_draft, "complete_json", fake)
    d = client.post(f"/api/applications/{app['id']}/follow-up-draft").json()
    assert d["source"] == "llm"
    assert d["subject"] == "Checking in now"  # one line
    assert d["body"] == "Hello there"
    assert d["note"] is None
    assert "Company: Acme" in seen["prompt"]


@pytest.mark.parametrize(
    "result",
    [LLMError("boom"), {"subject": "", "body": "x"}, {"subject": 3, "body": None}, ["no"]],
)
def test_draft_falls_back_on_llm_failure(client, monkeypatch, result):
    app = _app(client)

    def fake(db, messages, *, temperature=0.0):
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(follow_up_draft, "complete_json", fake)
    d = client.post(f"/api/applications/{app['id']}/follow-up-draft").json()
    assert d["source"] == "template"
    assert d["note"]
