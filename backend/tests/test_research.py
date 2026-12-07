"""Research agent: SSRF guard, size cap, proposals and apply. Network + LLM mocked."""

from __future__ import annotations

import socket

import pytest

from app.schemas import ParsedJob
from app.services import research

# hostname -> IP the fake resolver hands back
HOSTS = {
    "jobs.example.com": "93.184.216.34",
    "careers.example.com": "93.184.216.35",
    "evil.example.com": "127.0.0.1",
    "metadata.example.com": "169.254.169.254",
    "lan.example.com": "192.168.1.10",
    "mapped.example.com": "::ffff:10.0.0.1",
}


class FakeResponse:
    def __init__(self, status=200, headers=None, body=b""):
        self.status = status
        self._headers = {k.lower(): v for k, v in (headers or {}).items()}
        self._body = body

    def getheader(self, name, default=None):
        return self._headers.get(name.lower(), default)

    def read(self, amt=None):
        return self._body if amt is None else self._body[:amt]


class FakeNet:
    """Routes keyed by (host, path); records every (host, ip) connection opened."""

    def __init__(self):
        self.routes: dict[tuple[str, str], FakeResponse] = {}
        self.opened: list[tuple[str, str]] = []

    def __setitem__(self, key, value):
        self.routes[key] = value


class FakeConnection:
    def __init__(self, net, host):
        self.net = net
        self.host = host
        self.response = None

    def request(self, method, path, headers=None):
        self.response = self.net.routes.get((self.host, path), FakeResponse(404))

    def getresponse(self):
        return self.response

    def close(self):
        pass


@pytest.fixture()
def net(monkeypatch):
    fake = FakeNet()

    def fake_getaddrinfo(host, port, *args, **kwargs):
        ip = HOSTS.get(host, host)
        family = socket.AF_INET6 if ":" in ip else socket.AF_INET
        return [(family, socket.SOCK_STREAM, 6, "", (ip, port))]

    def fake_open(scheme, host, port, ip):
        fake.opened.append((host, ip))
        return FakeConnection(fake, host)

    monkeypatch.setattr(research.socket, "getaddrinfo", fake_getaddrinfo)
    monkeypatch.setattr(research, "_open", fake_open)
    monkeypatch.setattr(research, "MIN_INTERVAL_S", 0)
    monkeypatch.setattr(research, "_fetch_times", [])
    research.clear_cache()
    yield fake
    research.clear_cache()


HTML = (
    b"<html><head><title>Backend Engineer - Acme</title>"
    b"<script>var tracking = 1;</script></head>"
    b"<body><h1>Backend Engineer</h1><p>Remote, US. $150k-$180k.</p></body></html>"
)


@pytest.fixture()
def fake_llm(monkeypatch):
    calls: list[str] = []

    def fake_parse(db, text):
        calls.append(text)
        return ParsedJob(
            company="Acme",
            title="Backend Engineer",
            location="Remote, US",
            salary="$150k-$180k",
            description="Build APIs.",
            skills=["Python", "Postgres"],
        )

    monkeypatch.setattr(research, "parse_job_listing", fake_parse)
    return calls


# --- SSRF guard -------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://evil.example.com/",
        "http://metadata.example.com/latest/meta-data",
        "http://lan.example.com/",
        "http://mapped.example.com/",
        "http://127.0.0.1/",
        "http://[::1]/",
        "http://10.1.2.3/",
    ],
)
def test_private_addresses_are_blocked(net, url):
    with pytest.raises(research.UnsafeURLError):
        research.fetch_url(url)
    assert net.opened == []  # never even connected


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://jobs.example.com/", "gopher://x/"])
def test_non_http_schemes_are_blocked(net, url):
    with pytest.raises(research.UnsafeURLError):
        research.fetch_url(url)


def test_redirect_to_private_address_is_blocked(net):
    net[("jobs.example.com", "/job/1")] = FakeResponse(
        302, {"Location": "http://evil.example.com/admin"}
    )
    with pytest.raises(research.UnsafeURLError):
        research.fetch_url("https://jobs.example.com/job/1")
    assert [h for h, _ in net.opened] == ["jobs.example.com"]


def test_redirects_are_followed_and_pinned_to_vetted_ip(net):
    net[("jobs.example.com", "/job/1")] = FakeResponse(
        301, {"Location": "https://careers.example.com/listing?id=1"}
    )
    net[("careers.example.com", "/listing?id=1")] = FakeResponse(
        200, {"Content-Type": "text/html"}, HTML
    )
    page = research.fetch_url("https://jobs.example.com/job/1")
    assert page.url == "https://careers.example.com/listing?id=1"
    assert net.opened == [
        ("jobs.example.com", "93.184.216.34"),
        ("careers.example.com", "93.184.216.35"),
    ]


def test_redirect_loop_gives_up(net):
    net[("jobs.example.com", "/a")] = FakeResponse(302, {"Location": "/a"})
    with pytest.raises(research.FetchError, match="redirects"):
        research.fetch_url("https://jobs.example.com/a")
    assert len(net.opened) == research.MAX_REDIRECTS + 1


# --- Size cap / content -----------------------------------------------------


def test_oversized_body_is_rejected(net):
    net[("jobs.example.com", "/big")] = FakeResponse(
        200, {"Content-Type": "text/html"}, b"x" * (research.MAX_BYTES + 10)
    )
    with pytest.raises(research.FetchError, match="too large"):
        research.fetch_url("https://jobs.example.com/big")


def test_oversized_content_length_is_rejected_before_reading(net):
    net[("jobs.example.com", "/big")] = FakeResponse(
        200, {"Content-Type": "text/html", "Content-Length": str(research.MAX_BYTES + 1)}, b""
    )
    with pytest.raises(research.FetchError, match="too large"):
        research.fetch_url("https://jobs.example.com/big")


def test_html_to_text_strips_scripts_and_keeps_json_ld():
    html = (
        "<html><head><title>Role</title><script>secret()</script>"
        '<script type="application/ld+json">{"@type": "JobPosting", '
        '"title": "Data Engineer", "description": "<p>Spark</p>"}</script></head>'
        "<body><p>Visible text</p></body></html>"
    )
    text = research.html_to_text(html)
    assert "Visible text" in text
    assert "Data Engineer" in text and "Spark" in text
    assert "secret()" not in text and "<p>" not in text


# --- Rate limit / cache -----------------------------------------------------


def test_hourly_rate_limit(net, monkeypatch):
    monkeypatch.setattr(research, "MAX_FETCHES_PER_HOUR", 1)
    net[("jobs.example.com", "/job/1")] = FakeResponse(200, {"Content-Type": "text/html"}, HTML)
    research.fetch_url("https://jobs.example.com/job/1")
    with pytest.raises(research.RateLimitedError):
        research.fetch_url("https://jobs.example.com/job/1")


def test_research_url_is_cached(net, fake_llm):
    net[("jobs.example.com", "/job/1")] = FakeResponse(200, {"Content-Type": "text/html"}, HTML)
    research.research_url(None, "https://jobs.example.com/job/1")
    research.research_url(None, "https://jobs.example.com/job/1")
    assert len(net.opened) == 1
    assert len(fake_llm) == 1
    assert "var tracking" not in fake_llm[0]


# --- Endpoints --------------------------------------------------------------


def _create(client, **fields):
    body = {"company": "Acme", "title": "Unknown", "status": "applied", **fields}
    return client.post("/api/applications", json=body).json()


def test_proposal_only_fills_empty_fields(client, net, fake_llm):
    net[("jobs.example.com", "/job/1")] = FakeResponse(200, {"Content-Type": "text/html"}, HTML)
    app = _create(client, url="https://jobs.example.com/job/1", location="NYC (hybrid)")

    r = client.post(f"/api/applications/{app['id']}/research")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["source_url"] == "https://jobs.example.com/job/1"
    proposed = {d["field"]: d["proposed"] for d in data["diff"]}
    assert proposed == {
        "title": "Backend Engineer",
        "salary": "$150k-$180k",
        "skills": "Python, Postgres",
        "description": "Build APIs.",
    }
    # Everything extracted is still reported, but location isn't proposed.
    assert data["fields"]["location"] == "Remote, US"

    # Proposing never writes anything.
    detail = client.get(f"/api/applications/{app['id']}").json()
    assert detail["title"] == "Unknown"


def test_proposal_with_overwrite_includes_filled_fields(client, net, fake_llm):
    net[("jobs.example.com", "/job/1")] = FakeResponse(200, {"Content-Type": "text/html"}, HTML)
    app = _create(client, location="NYC (hybrid)")

    r = client.post(
        f"/api/applications/{app['id']}/research",
        json={"url": "https://jobs.example.com/job/1", "overwrite": True},
    )
    diff = {d["field"]: d for d in r.json()["diff"]}
    assert diff["location"]["overwrites"] is True
    assert diff["location"]["current"] == "NYC (hybrid)"
    assert diff["url"]["proposed"] == "https://jobs.example.com/job/1"
    assert diff["title"]["overwrites"] is False


def test_research_without_url_is_rejected(client, net):
    app = _create(client)
    r = client.post(f"/api/applications/{app['id']}/research")
    assert r.status_code == 400
    assert "paste" in r.json()["detail"]


def test_research_blocked_url_returns_400(client, net):
    app = _create(client)
    r = client.post(
        f"/api/applications/{app['id']}/research", json={"url": "http://evil.example.com/"}
    )
    assert r.status_code == 400
    assert "private" in r.json()["detail"]


def test_apply_writes_accepted_fields_and_records_event(client):
    app = _create(client, location="NYC (hybrid)")
    r = client.post(
        f"/api/applications/{app['id']}/research/apply",
        json={
            "fields": {"title": "Backend Engineer", "location": "Remote", "salary": "$150k"},
            "source_url": "https://jobs.example.com/job/1",
        },
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["title"] == "Backend Engineer"
    assert data["salary"] == "$150k"
    assert data["location"] == "NYC (hybrid)"  # user data kept without overwrite
    note = data["events"][0]["note"]
    assert data["events"][0]["source"] == "system"
    assert "title" in note and "salary" in note and "location" not in note
    assert "https://jobs.example.com/job/1" in note


def test_apply_with_overwrite_replaces_user_fields(client):
    app = _create(client, location="NYC (hybrid)")
    r = client.post(
        f"/api/applications/{app['id']}/research/apply",
        json={"fields": {"location": "Remote"}, "overwrite": True},
    )
    assert r.json()["location"] == "Remote"


def test_apply_rejects_unknown_fields(client):
    app = _create(client)
    r = client.post(
        f"/api/applications/{app['id']}/research/apply",
        json={"fields": {"status": "offer"}},
    )
    assert r.status_code == 400
    assert client.get(f"/api/applications/{app['id']}").json()["status"] == "applied"


def test_apply_with_nothing_new_adds_no_event(client):
    app = _create(client, title="SWE")
    r = client.post(
        f"/api/applications/{app['id']}/research/apply",
        json={"fields": {"title": "Other"}},
    )
    assert r.json()["title"] == "SWE"
    assert len(r.json()["events"]) == 1  # just "Application created"
