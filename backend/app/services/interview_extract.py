"""Find proposed interview times (date, time, timezone, video link) in email text.

Pure text processing, no database or LLM: the poller turns the result into a
suggestion the user has to confirm. Anything ambiguous is left blank rather than
guessed, in particular the timezone: "2:00 PM" with no zone stays a wall-clock
time for the user to place.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MAX_PROPOSALS = 5
_MIN_DURATION, _MAX_DURATION = 5, 480

_MONTHS = {
    name: i
    for i, names in enumerate(
        [
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ],
        start=1,
    )
    for name in names
}

# Abbreviations are mapped to the region's zone rather than a fixed offset, so
# "ET" in July and in January both resolve correctly through the date.
_ZONE_ABBREVIATIONS = {
    "ET": "America/New_York",
    "EST": "America/New_York",
    "EDT": "America/New_York",
    "CT": "America/Chicago",
    "CST": "America/Chicago",
    "CDT": "America/Chicago",
    "MT": "America/Denver",
    "MST": "America/Denver",
    "MDT": "America/Denver",
    "PT": "America/Los_Angeles",
    "PST": "America/Los_Angeles",
    "PDT": "America/Los_Angeles",
    "AKST": "America/Anchorage",
    "AKDT": "America/Anchorage",
    "HST": "Pacific/Honolulu",
    "UTC": "UTC",
    "GMT": "UTC",
    "Z": "UTC",
    "BST": "Europe/London",
    "CET": "Europe/Paris",
    "CEST": "Europe/Paris",
    "EET": "Europe/Athens",
    "EEST": "Europe/Athens",
    "AEST": "Australia/Sydney",
    "AEDT": "Australia/Sydney",
}
_ZONE_PHRASES = {
    "eastern": "America/New_York",
    "central": "America/Chicago",
    "mountain": "America/Denver",
    "pacific": "America/Los_Angeles",
}

_MON = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|"
    r"Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)
_WEEKDAY = r"(?:(?:Mon|Tue|Tues|Wed|Thu|Thur|Thurs|Fri|Sat|Sun)[a-z]*\.?,?\s+)?"
_DATE = (
    rf"(?:{_WEEKDAY}(?P<mon>{_MON})\.?\s+(?P<day>\d{{1,2}})(?:st|nd|rd|th)?"
    rf"(?:,?\s+(?P<year>\d{{4}}))?"
    rf"|{_WEEKDAY}(?P<day2>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<mon2>{_MON})\.?"
    rf"(?:,?\s+(?P<year2>\d{{4}}))?"
    r"|(?P<m3>\d{1,2})/(?P<d3>\d{1,2})/(?P<y3>\d{4}|\d{2})"
    r"|(?P<y4>\d{4})-(?P<m4>\d{2})-(?P<d4>\d{2}))"
)
# A time needs am/pm or minutes ("14:00"); a bare "3" is not a time.
_TIME1 = r"(?P<h1>\d{1,2})(?::(?P<n1>\d{2}))?\s*(?P<a1>[ap]\.?m\b\.?)?"
_TIME2 = r"(?P<h2>\d{1,2})(?::(?P<n2>\d{2}))?\s*(?P<a2>[ap]\.?m\b\.?)?"
_RANGE = rf"{_TIME1}(?:\s*(?:-|–|—|to)\s*{_TIME2})?"
_ZONE = (
    r"(?:\s*\(?(?P<tz>(?:UTC|GMT)\s?[+-]\d{1,2}(?::?\d{2})?"
    r"|(?:Eastern|Central|Mountain|Pacific)(?:\s+(?:Standard|Daylight))?\s+Time"
    r"|[A-Za-z]+/[A-Za-z_]+(?:/[A-Za-z_]+)?"
    r"|[A-Z]{1,4})\)?)?"
)
_FILLER = r"(?:\s*[,@|:–—-]?\s*(?:at|from|@|starting at|beginning at)?\s*[,@|:–—-]?\s*)"

_DATE_FIRST = re.compile(rf"{_DATE}{_FILLER}{_RANGE}(?![\d:])(?:{_ZONE})", re.IGNORECASE)
# Re-using the group names needs a second copy with different ones.
_TIME_FIRST = re.compile(
    rf"{_RANGE}(?![\d:]){_ZONE}\s*(?:on|,)?\s*{_DATE}".replace("?P<", "?P<t_"),
    re.IGNORECASE,
)

_OFFSET = re.compile(r"(?:UTC|GMT)\s?([+-])(\d{1,2})(?::?(\d{2}))?", re.IGNORECASE)

_VIDEO_HOSTS = (
    "zoom.us",
    "zoomgov.com",
    "teams.microsoft.com",
    "teams.live.com",
    "meet.google.com",
    "webex.com",
    "gotomeeting.com",
    "goto.com",
    "whereby.com",
    "bluejeans.com",
    "chime.aws",
    "around.co",
    "hangouts.google.com",
)
_URL = re.compile(r"https?://[^\s<>\"'\])]+", re.IGNORECASE)

# Only mail about talking to someone is mined for times; a deadline or a
# start date in an offer or assessment email is not an interview.
_INTERVIEW_WORDS = re.compile(
    r"\b(interview|phone screen|screening call|call|chat|conversation|meeting|"
    r"meet with|zoom|teams|google meet|webex|on-?site|schedul\w*|invite|invitation)\b",
    re.IGNORECASE,
)
_DECLINE_WORDS = re.compile(
    r"\b(unfortunately|regret to inform|not (?:be )?moving forward|"
    r"decided to (?:move|proceed) forward with other)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ProposedTime:
    local: datetime  # wall-clock time as written (naive)
    timezone: str | None  # IANA name; None when the email names no (known) zone
    duration_minutes: int | None = None

    @property
    def scheduled_at(self) -> datetime | None:
        if self.timezone is None:
            return None
        return resolve_local(self.local, self.timezone)


def valid_timezone(name: str) -> bool:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return False
    return True


def resolve_local(local: datetime, zone_name: str) -> datetime:
    """Aware UTC instant for a wall-clock time in an IANA zone.

    A time that falls in a spring-forward gap resolves with the offset in force
    before the change; an ambiguous time in a fall-back hour resolves to its
    first occurrence.
    """
    zoned = local.replace(tzinfo=ZoneInfo(zone_name), fold=0)
    return zoned.astimezone(timezone.utc)


def _zone_name(raw: str | None) -> str | None:
    """IANA name for a zone as written in an email, or None if not recognised."""
    if not raw:
        return None
    raw = raw.strip()
    if raw.upper() in _ZONE_ABBREVIATIONS:
        return _ZONE_ABBREVIATIONS[raw.upper()]
    phrase = raw.split()[0].lower()
    if raw.lower().endswith("time") and phrase in _ZONE_PHRASES:
        return _ZONE_PHRASES[phrase]
    if "/" in raw:
        return raw if valid_timezone(raw) else None
    offset = _OFFSET.fullmatch(raw)
    if offset:
        sign, hours, minutes = offset.groups()
        total = int(hours) * 60 + int(minutes or 0)
        if total > 14 * 60 or total % 60:
            return None  # IANA has no fixed-offset names for part-hour offsets
        if total == 0:
            return "UTC"
        # Etc/GMT zones have inverted signs: UTC+2 is Etc/GMT-2.
        return f"Etc/GMT{'-' if sign == '+' else '+'}{total // 60}"
    return None


def _hour_24(hour: int, meridiem: str | None) -> int | None:
    if meridiem:
        if not 1 <= hour <= 12:
            return None
        pm = meridiem.lower().startswith("p")
        return (hour % 12) + (12 if pm else 0)
    return hour if 0 <= hour <= 23 else None


def _times(m: re.Match[str], prefix: str) -> tuple[tuple[int, int], int | None] | None:
    """((hour, minute), duration) from the time groups of a match, or None."""
    g = lambda name: m.group(f"{prefix}{name}")  # noqa: E731
    h1, n1, a1 = g("h1"), g("n1"), g("a1")
    h2, n2, a2 = g("h2"), g("n2"), g("a2")
    if not a1 and n1 is None:
        return None  # "3" or "14" alone
    if h2 is not None and not a2 and n2 is None:
        h2 = None  # "March 4 at 2pm - 10": not a range
    # "2:00 - 3:00 PM": the first time borrows the meridiem of the second.
    a1_eff = a1 or a2
    start_h = _hour_24(int(h1), a1_eff)
    if start_h is None or (n1 is not None and int(n1) > 59):
        return None
    duration = None
    if h2 is not None:
        end_h = _hour_24(int(h2), a2)
        if end_h is not None and (n2 is None or int(n2) <= 59):
            if not a1 and a2 and end_h * 60 + int(n2 or 0) <= start_h * 60 + int(n1 or 0):
                start_h = _hour_24(int(h1), "am" if a2.lower().startswith("p") else "pm")
            if start_h is not None:
                span = end_h * 60 + int(n2 or 0) - (start_h * 60 + int(n1 or 0))
                if _MIN_DURATION <= span <= _MAX_DURATION:
                    duration = span
    return (start_h, int(n1 or 0)), duration


def _date_from(m: re.Match[str], prefix: str, reference: date) -> date | None:
    g = lambda name: m.group(f"{prefix}{name}")  # noqa: E731
    try:
        if g("mon") or g("mon2"):
            month = _MONTHS[(g("mon") or g("mon2")).lower().rstrip(".")]
            day = int(g("day") or g("day2"))
            year_text = g("year") or g("year2")
        elif g("m3"):
            month, day = int(g("m3")), int(g("d3"))
            if month > 12 >= day:  # 25/12/2026: day first
                month, day = day, month
            year = int(g("y3"))
            year_text = str(year + 2000 if year < 100 else year)
        else:
            month, day, year_text = int(g("m4")), int(g("d4")), g("y4")
        if year_text:
            return date(int(year_text), month, day)
        # No year: the next occurrence, tolerating an email sent the day before.
        candidate = date(reference.year, month, day)
        if candidate < reference - timedelta(days=1):
            candidate = date(reference.year + 1, month, day)
        return candidate
    except (ValueError, KeyError):
        return None


def extract_video_link(text: str) -> str | None:
    """First conferencing link (Zoom, Meet, Teams, ...) in the text."""
    for match in _URL.finditer(text or ""):
        url = match.group(0).rstrip(".,;:!?")
        host = re.sub(r"^https?://", "", url, flags=re.IGNORECASE).split("/", 1)[0]
        host = host.split("@")[-1].split(":")[0].lower()
        if any(host == h or host.endswith("." + h) for h in _VIDEO_HOSTS):
            return url
    return None


def guess_kind(text: str, video_link: str | None) -> str | None:
    lowered = (text or "").lower()
    if re.search(r"\b(on-?site|in[- ]person|our office)\b", lowered):
        return "onsite"
    if re.search(r"\b(technical|coding|system design|pair programming)\b", lowered):
        return "technical"
    if video_link or re.search(r"\b(zoom|google meet|teams|video)\b", lowered):
        return "video"
    if re.search(r"\b(phone|call)\b", lowered):
        return "phone"
    return None


def looks_like_interview(text: str) -> bool:
    return bool(_INTERVIEW_WORDS.search(text or "")) and not _DECLINE_WORDS.search(text or "")


def extract_proposed_times(text: str, reference: datetime | None = None) -> list[ProposedTime]:
    """Date/time mentions in ``text``, in order, without duplicates."""
    if not text:
        return []
    ref = (reference or datetime.now(timezone.utc)).date()
    found: list[tuple[int, int, ProposedTime]] = []

    for regex, prefix in ((_DATE_FIRST, ""), (_TIME_FIRST, "t_")):
        for m in regex.finditer(text):
            when = _times(m, prefix)
            day = _date_from(m, prefix, ref)
            if when is None or day is None:
                continue
            (hour, minute), duration = when
            zone = _zone_name(m.group(f"{prefix}tz"))
            found.append(
                (
                    m.start(),
                    m.end(),
                    ProposedTime(
                        local=datetime(day.year, day.month, day.day, hour, minute),
                        timezone=zone,
                        duration_minutes=duration,
                    ),
                )
            )

    found.sort(key=lambda item: item[0])
    result: list[ProposedTime] = []
    last_end = -1
    for start, end, proposal in found:
        if start < last_end:
            continue  # same text matched by both patterns
        last_end = end
        if any(p.local == proposal.local and p.timezone == proposal.timezone for p in result):
            continue
        result.append(proposal)
    return result[:MAX_PROPOSALS]
