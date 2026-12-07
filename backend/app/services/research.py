"""Research agent: fetch a known job-listing URL and propose enrichment.

Runs on demand from the UI only — never on the email sync path. It only fetches
URLs already stored on the application or pasted by the user (no web search),
and every fetch goes through an SSRF guard, a size cap, a rate limit and a
24h cache so nothing hammers job sites.
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import socket
import ssl
import threading
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from sqlalchemy.orm import Session

from ..models import Application
from ..schemas import ParsedJob
from ..version import __version__
from .parser import parse_job_listing
from .suggestion_service import is_placeholder_title

MAX_BYTES = 2 * 1024 * 1024
TIMEOUT_S = 10
MAX_REDIRECTS = 5
CACHE_TTL_S = 24 * 3600
MIN_INTERVAL_S = 1.0
MAX_FETCHES_PER_HOUR = 30

# Application fields the research agent may fill, in display order.
RESEARCH_FIELDS = ("title", "location", "salary", "skills", "description", "url")
# Column limits from models.Application, so an apply can never fail on length.
FIELD_MAX_LEN = {"title": 255, "location": 255, "salary": 255, "url": 1024}


class ResearchError(Exception):
    status_code = 400


class UnsafeURLError(ResearchError):
    status_code = 400


class FetchError(ResearchError):
    status_code = 502


class RateLimitedError(ResearchError):
    status_code = 429


@dataclass
class FetchedPage:
    url: str  # final URL after redirects
    content_type: str
    body: bytes


# --- SSRF guard -------------------------------------------------------------


def _is_public_ip(ip: str) -> bool:
    addr = ipaddress.ip_address(ip.split("%", 1)[0])
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return addr.is_global and not addr.is_multicast


def resolve_public(host: str, port: int) -> str:
    """Resolve host and return an address to connect to, or raise if any is private.

    Every resolved address must be public, so a host that round-robins between a
    public and a private IP is rejected rather than gambled on.
    """
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise FetchError(f"Could not resolve {host}") from exc
    addrs = [info[4][0] for info in infos]
    if not addrs:
        raise FetchError(f"Could not resolve {host}")
    for ip in addrs:
        if not _is_public_ip(ip):
            raise UnsafeURLError(f"Refusing to fetch {host}: it resolves to a private address")
    return addrs[0]


def _check_url(url: str) -> tuple[str, str, int, str]:
    """Validate scheme/host and return (scheme, host, port, path_with_query)."""
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise UnsafeURLError("Only http(s) URLs can be researched")
    if parts.username or parts.password:
        raise UnsafeURLError("URLs with credentials are not allowed")
    host = parts.hostname
    if not host:
        raise UnsafeURLError("URL has no host")
    try:
        port = parts.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise UnsafeURLError("URL has an invalid port") from exc
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    return scheme, host, port, path


# --- Rate limiting ----------------------------------------------------------

_rate_lock = threading.Lock()
_fetch_times: list[float] = []


def _throttle() -> None:
    """At most one fetch per MIN_INTERVAL_S and MAX_FETCHES_PER_HOUR overall."""
    with _rate_lock:
        now = time.monotonic()
        _fetch_times[:] = [t for t in _fetch_times if now - t < 3600]
        if len(_fetch_times) >= MAX_FETCHES_PER_HOUR:
            raise RateLimitedError("Research rate limit reached; try again later")
        if _fetch_times:
            wait = MIN_INTERVAL_S - (now - _fetch_times[-1])
            if wait > 0:
                time.sleep(wait)
                now = time.monotonic()
        _fetch_times.append(now)


# --- Fetching ---------------------------------------------------------------


def _ssl_context() -> ssl.SSLContext:
    # Some Python installs (notably on Windows) can't verify common sites with
    # their default store; certifi ships with litellm/httpx, so prefer it.
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _open(scheme: str, host: str, port: int, ip: str) -> http.client.HTTPConnection:
    """A connection pinned to the already-vetted IP (no DNS rebinding window)."""
    if scheme == "https":
        conn: http.client.HTTPConnection = http.client.HTTPSConnection(
            host, port, timeout=TIMEOUT_S, context=_ssl_context()
        )
    else:
        conn = http.client.HTTPConnection(host, port, timeout=TIMEOUT_S)
    # TLS still verifies against `host` (SNI + cert); only the TCP target is pinned.
    conn._create_connection = (  # type: ignore[attr-defined]
        lambda _addr, timeout, source_address: socket.create_connection(
            (ip, port), timeout, source_address
        )
    )
    return conn


def fetch_url(url: str) -> FetchedPage:
    """GET a public http(s) URL, re-checking every redirect hop."""
    for _ in range(MAX_REDIRECTS + 1):
        scheme, host, port, path = _check_url(url)
        ip = resolve_public(host, port)
        _throttle()
        conn = _open(scheme, host, port, ip)
        try:
            conn.request(
                "GET",
                path,
                headers={
                    "Host": host if port in (80, 443) else f"{host}:{port}",
                    "User-Agent": f"AppTracker/{__version__} (job listing research)",
                    "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9",
                    "Accept-Encoding": "identity",
                },
            )
            resp = conn.getresponse()
            if resp.status in (301, 302, 303, 307, 308):
                location = resp.getheader("Location")
                if not location:
                    raise FetchError(f"Redirect from {url} had no Location")
                url = urljoin(url, location)
                continue
            if resp.status >= 400:
                raise FetchError(f"The listing returned HTTP {resp.status}")
            length = resp.getheader("Content-Length")
            if length and length.isdigit() and int(length) > MAX_BYTES:
                raise FetchError("The listing page is too large (over 2 MB)")
            body = resp.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES:
                raise FetchError("The listing page is too large (over 2 MB)")
            return FetchedPage(
                url=url,
                content_type=(resp.getheader("Content-Type") or "").lower(),
                body=body,
            )
        except (OSError, http.client.HTTPException) as exc:
            raise FetchError(f"Could not fetch the listing: {exc}") from exc
        finally:
            conn.close()
    raise FetchError("Too many redirects")


# --- Text extraction --------------------------------------------------------


def html_to_text(html: str) -> str:
    """Visible page text, plus any JSON-LD JobPosting (common on ATS pages)."""
    soup = BeautifulSoup(html, "html.parser")
    parts: list[str] = []
    for script in soup.find_all("script", type="application/ld+json"):
        raw = script.string or ""
        if "JobPosting" in raw:
            try:
                data = json.loads(raw)
                raw = json.dumps(data, ensure_ascii=False)
            except json.JSONDecodeError:
                pass
            # Descriptions in JSON-LD are often HTML themselves.
            parts.append(BeautifulSoup(raw, "html.parser").get_text(" ", strip=True))
    for tag in soup(["script", "style", "noscript", "template", "svg"]):
        tag.decompose()
    if soup.title and soup.title.string:
        parts.insert(0, soup.title.string.strip())
    parts.append(soup.get_text("\n", strip=True))
    return "\n\n".join(p for p in parts if p)


def _page_text(page: FetchedPage) -> str:
    ctype = page.content_type
    if ctype and not (ctype.startswith("text/") or "xhtml" in ctype):
        raise FetchError(f"The listing is not a web page ({ctype.split(';')[0]})")
    charset = "utf-8"
    if "charset=" in ctype:
        charset = ctype.split("charset=", 1)[1].split(";")[0].strip() or "utf-8"
    try:
        text = page.body.decode(charset, errors="replace")
    except LookupError:
        text = page.body.decode("utf-8", errors="replace")
    if ctype.startswith("text/plain"):
        return text
    return html_to_text(text)


# --- Cache ------------------------------------------------------------------

_cache_lock = threading.Lock()
_cache: dict[str, tuple[float, ParsedJob, str]] = {}


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def research_url(db: Session, url: str) -> tuple[ParsedJob, str]:
    """Fetch + LLM-parse a listing. Returns (parsed, final_url); cached 24h by URL."""
    key = url.strip()
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < CACHE_TTL_S:
            return hit[1], hit[2]
    page = fetch_url(key)
    text = _page_text(page)
    if not text.strip():
        raise FetchError("The listing page had no readable text")
    parsed = parse_job_listing(db, text)
    with _cache_lock:
        _cache[key] = (time.monotonic(), parsed, page.url)
    return parsed, page.url


# --- Proposal ---------------------------------------------------------------


def is_empty_field(app: Application, field: str) -> bool:
    value = getattr(app, field)
    if field == "title":
        return is_placeholder_title(value)
    return not (value or "").strip()


def _proposed_values(parsed: ParsedJob, final_url: str) -> dict[str, str | None]:
    skills = ", ".join(s.strip() for s in parsed.skills if s and s.strip())
    return {
        "title": parsed.title,
        "location": parsed.location,
        "salary": parsed.salary,
        "skills": skills or None,
        "description": parsed.description,
        # The page we actually read is the most trustworthy listing link.
        "url": final_url,
    }


def clean_value(field: str, value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    limit = FIELD_MAX_LEN.get(field)
    return value[:limit] if limit else value


def build_proposal(
    app: Application, parsed: ParsedJob, final_url: str, *, overwrite: bool = False
) -> tuple[dict[str, str | None], list[dict]]:
    """All extracted values, plus the per-field diff worth showing the user.

    A field is only proposed when the listing has a value that differs from the
    current one, and the current one is empty/placeholder (or overwrite is on).
    """
    fields = {f: clean_value(f, v) for f, v in _proposed_values(parsed, final_url).items()}
    diff: list[dict] = []
    for field in RESEARCH_FIELDS:
        proposed = fields[field]
        if not proposed:
            continue
        current = getattr(app, field)
        if (current or "").strip() == proposed:
            continue
        empty = is_empty_field(app, field)
        if not empty and not overwrite:
            continue
        diff.append(
            {
                "field": field,
                "current": current,
                "proposed": proposed,
                "overwrites": not empty,
            }
        )
    return fields, diff
