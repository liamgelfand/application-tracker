"""Base resume setting and per-application tailoring suggestions."""

from __future__ import annotations

import pytest

from app.services import resume_tailor
from app.services.llm.service import LLMError, LLMNotConfigured

RESUME = """Jane Doe
- Built REST APIs in Python and FastAPI serving 2M requests a day
- Led migration of a monolith to PostgreSQL
"""

DESCRIPTION = (
    "We need an engineer who knows Python, Kubernetes and PostgreSQL. "
    "You will build APIs. Kubernetes experience is a must; Kubernetes again."
)


def _app(client, **extra):
    payload = {"company": "Acme", "title": "Backend Engineer", "status": "applied", **extra}
    r = client.post("/api/applications", json=payload)
    assert r.status_code == 201
    return r.json()


def _set_resume(client, text=RESUME):
    r = client.patch("/api/settings", json={"resume_text": text})
    assert r.status_code == 200
    return r.json()


def _tailor(client, app_id):
    return client.post(f"/api/applications/{app_id}/resume-tailoring")


# ---------- Settings ----------
def test_resume_setting_roundtrip_and_null_guard(client):
    assert client.get("/api/settings").json()["resume_text"] == ""
    assert _set_resume(client, "  hello resume  ")["resume_text"] == "hello resume"
    # null leaves it alone; an empty string clears it
    assert client.patch("/api/settings", json={"resume_text": None}).json()["resume_text"] == "hello resume"
    assert client.patch("/api/settings", json={"resume_text": ""}).json()["resume_text"] == ""


def test_resume_setting_too_long_rejected(client):
    r = client.patch("/api/settings", json={"resume_text": "x" * 30001})
    assert r.status_code == 422


# ---------- Endpoint preconditions ----------
def test_requires_resume_and_posting_text(client):
    app = _app(client, description=DESCRIPTION)
    assert _tailor(client, app["id"]).status_code == 400
    _set_resume(client)
    bare = _app(client, company="Bare")
    assert _tailor(client, bare["id"]).status_code == 400
    assert _tailor(client, 9999).status_code == 404


# ---------- Deterministic fallback ----------
def test_keyword_report_when_llm_not_configured(client):
    app = _app(client, description=DESCRIPTION, skills="Python, Kubernetes, PostgreSQL")
    _set_resume(client)
    r = _tailor(client, app["id"])
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["source"] == "keywords"
    assert "No AI provider" in data["note"]
    assert "Kubernetes" in data["missing_keywords"]
    assert {"Python", "PostgreSQL"} <= set(data["matched_keywords"])
    assert data["bullet_suggestions"] == [] and data["cover_letter"] is None


def test_keyword_match_is_whole_word():
    assert resume_tailor._contains_term("I know JavaScript", "java") is False
    assert resume_tailor._contains_term("I know Java.", "java") is True
    assert resume_tailor._contains_term("wrote C++ daily", "C++") is True


# ---------- LLM path ----------
def _llm(monkeypatch, result):
    def fake(db, messages, **kw):
        fake.messages = messages
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(resume_tailor, "complete_json", fake)
    return fake


def test_llm_output_used_and_prompt_forbids_fabrication(client, monkeypatch):
    app = _app(client, description=DESCRIPTION, skills="Kubernetes")
    _set_resume(client)
    fake = _llm(
        monkeypatch,
        {
            "bullets": [
                {
                    "original": "- Built REST APIs in Python and FastAPI serving 2M requests a day",
                    "suggested": "Built and scaled REST APIs (Python, FastAPI) at 2M requests/day",
                }
            ],
            "cover_letter": "Dear team,\n...\n[Your name]",
        },
    )
    data = _tailor(client, app["id"]).json()
    assert data["source"] == "llm"
    assert len(data["bullet_suggestions"]) == 1
    assert data["cover_letter"].startswith("Dear team")
    assert "Kubernetes" in data["missing_keywords"]  # gaps stay deterministic
    system = fake.messages[0]["content"]
    assert "Never invent" in system and "ONLY facts" in system
    assert "Jane Doe" in fake.messages[1]["content"]


def test_ungrounded_bullets_are_dropped(client, monkeypatch):
    app = _app(client, description=DESCRIPTION)
    _set_resume(client)
    _llm(
        monkeypatch,
        {
            "bullets": [
                {"original": "Ran a team of 50 at Google", "suggested": "Led 50 engineers"},
                {"original": 5, "suggested": "x"},
                "junk",
            ],
            "cover_letter": "Hello\n[Your name]",
        },
    )
    data = _tailor(client, app["id"]).json()
    assert data["source"] == "llm"
    assert data["bullet_suggestions"] == []


@pytest.mark.parametrize(
    "result",
    [LLMNotConfigured("none"), LLMError("boom"), {"bullets": [], "cover_letter": ""}, ["nope"]],
)
def test_falls_back_to_keywords(client, monkeypatch, result):
    app = _app(client, description=DESCRIPTION)
    _set_resume(client)
    _llm(monkeypatch, result)
    data = _tailor(client, app["id"]).json()
    assert data["source"] == "keywords"
    assert data["note"]
