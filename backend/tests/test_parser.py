"""Job listing parser with a mocked LLM (no network)."""
from __future__ import annotations

from app.services import parser


def _mock(monkeypatch, reply: dict) -> list:
    calls: list = []

    def fake_complete_json(_db, messages, **_kw):
        calls.append(messages)
        return reply

    monkeypatch.setattr(parser, "complete_json", fake_complete_json)
    return calls


def test_parse_maps_fields(monkeypatch):
    calls = _mock(monkeypatch, {
        "company": "Acme",
        "title": "Backend Engineer",
        "location": "Remote",
        "url": "https://acme.example/jobs/1",
        "salary": "$150k",
        "source": "LinkedIn",
        "description": "Build APIs.",
        "skills": ["Python", "SQL"],
    })

    job = parser.parse_job_listing(None, "  Acme is hiring a Backend Engineer  ")

    assert job.company == "Acme"
    assert job.title == "Backend Engineer"
    assert job.skills == ["Python", "SQL"]
    user = calls[0][1]["content"]
    assert "Acme is hiring a Backend Engineer" in user
    assert calls[0][0]["role"] == "system"


def test_parse_splits_comma_skills_and_tolerates_missing(monkeypatch):
    _mock(monkeypatch, {"company": None, "skills": "Go, Rust , ,Kubernetes"})

    job = parser.parse_job_listing(None, "text")

    assert job.company is None
    assert job.title is None
    assert job.skills == ["Go", "Rust", "Kubernetes"]


def test_parse_caps_skills_and_input(monkeypatch):
    calls = _mock(monkeypatch, {"skills": [f"s{i}" for i in range(40)] + [7]})

    job = parser.parse_job_listing(None, "x" * 20000)

    assert len(job.skills) == 25
    assert all(isinstance(s, str) for s in job.skills)
    assert calls[0][1]["content"].count("x") <= 12000 + 50
