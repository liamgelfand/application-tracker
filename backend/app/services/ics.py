"""iCalendar (RFC 5545) output for interviews.

Times are written as UTC instants (``DTSTART:20260304T190000Z``), which every
calendar app resolves to the viewer's zone and which needs no VTIMEZONE block.
The interview's own zone is spelled out in the description instead.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from ..models import Application, Interview

PRODID = "-//Application Tracker//Interviews//EN"
# Minutes before the start that the reminder fires.
REMINDER_MINUTES = 30
_MAX_LINE_OCTETS = 75
# C0 controls other than tab and newline are not allowed in TEXT.
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")

KIND_LABELS = {
    "phone": "Phone interview",
    "video": "Video interview",
    "onsite": "Onsite interview",
    "technical": "Technical interview",
    "behavioral": "Behavioral interview",
    "final": "Final interview",
    "other": "Interview",
}


def escape_text(value: str) -> str:
    """Escape a TEXT value (RFC 5545 3.3.11)."""
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = _CONTROL_CHARS.sub("", value)
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def fold_line(line: str) -> str:
    """Fold to at most 75 octets per line, never splitting a UTF-8 character.

    Continuation lines start with one space, which counts toward their length.
    """
    out: list[str] = []
    current = ""
    size = 0
    limit = _MAX_LINE_OCTETS
    for ch in line:
        width = len(ch.encode("utf-8"))
        if size + width > limit:
            out.append(current)
            current, size, limit = " ", 1, _MAX_LINE_OCTETS
        current += ch
        size += width
    out.append(current)
    return "\r\n".join(out)


def format_utc(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("naive datetime; a timezone is required")
    return value.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _local_time_text(interview: Interview) -> str:
    try:
        zone = ZoneInfo(interview.timezone)
    except Exception:  # noqa: BLE001 - unknown stored zone: fall back to UTC
        zone = ZoneInfo("UTC")
    local = interview.scheduled_at.astimezone(zone)
    return f"{local:%A, %B} {local.day}, {local:%Y at %H:%M} {local.tzname()} ({zone.key})"


def _summary(interview: Interview, application: Application) -> str:
    label = KIND_LABELS.get(interview.kind, "Interview")
    return f"{label}: {application.company} - {application.title}"


def _description(interview: Interview, application: Application) -> str:
    lines = [f"{application.company} - {application.title}", _local_time_text(interview)]
    if interview.video_link:
        lines.append(f"Join: {interview.video_link}")
    if interview.location:
        lines.append(f"Location: {interview.location}")
    if interview.notes:
        lines.append("")
        lines.append(interview.notes)
    return "\n".join(lines)


def _event_lines(interview: Interview, application: Application, stamp: datetime) -> list[str]:
    start = interview.scheduled_at
    end = start + timedelta(minutes=interview.duration_minutes)
    summary = _summary(interview, application)
    lines = [
        "BEGIN:VEVENT",
        f"UID:interview-{interview.id}@apptracker.local",
        f"DTSTAMP:{format_utc(stamp)}",
        f"DTSTART:{format_utc(start)}",
        f"DTEND:{format_utc(end)}",
        f"SUMMARY:{escape_text(summary)}",
    ]
    where = interview.location or interview.video_link
    if where:
        lines.append(f"LOCATION:{escape_text(where)}")
    if interview.video_link:
        # URL is a URI value, not TEXT: no escaping (the schema limits it to http(s)).
        lines.append(f"URL:{interview.video_link}")
    lines.append(f"DESCRIPTION:{escape_text(_description(interview, application))}")
    if interview.updated_at is not None:
        updated = interview.updated_at
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=timezone.utc)
        lines.append(f"LAST-MODIFIED:{format_utc(updated)}")
    lines += [
        "STATUS:CONFIRMED",
        "TRANSP:OPAQUE",
        "BEGIN:VALARM",
        "ACTION:DISPLAY",
        f"DESCRIPTION:{escape_text('Reminder: ' + summary)}",
        f"TRIGGER:-PT{REMINDER_MINUTES}M",
        "END:VALARM",
        "END:VEVENT",
    ]
    return lines


def build_calendar(
    interviews: Iterable[Interview],
    *,
    name: str = "Interviews",
    now: datetime | None = None,
) -> str:
    """A VCALENDAR with one VEVENT per interview (each needs ``.application``)."""
    stamp = now or datetime.now(timezone.utc)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{escape_text(name)}",
    ]
    for interview in interviews:
        lines += _event_lines(interview, interview.application, stamp)
    lines.append("END:VCALENDAR")
    return "".join(fold_line(line) + "\r\n" for line in lines)
