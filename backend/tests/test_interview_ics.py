"""Interview .ics output (RFC 5545 shape) and extraction of times from email text."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.services import ics
from app.services.interview_extract import (
    extract_proposed_times,
    extract_video_link,
    looks_like_interview,
    resolve_local,
    valid_timezone,
)

UTC = timezone.utc


# ---------- A small RFC 5545 checker ----------
def unfold(raw: str) -> list[str]:
    assert "\r\n" in raw and "\n" not in raw.replace("\r\n", ""), "lines must end in CRLF"
    assert raw.endswith("\r\n")
    lines: list[str] = []
    for line in raw[:-2].split("\r\n"):
        assert len(line.encode("utf-8")) <= 75, f"line over 75 octets: {line!r}"
        if line.startswith((" ", "\t")):
            lines[-1] += line[1:]
        else:
            lines.append(line)
    return lines


def parse_calendar(raw: str) -> list[dict]:
    """Validate structure and return the VEVENTs as {NAME: value} dicts.

    A VEVENT's nested VALARM is returned under the "VALARM" key.
    """
    lines = unfold(raw)
    assert lines[0] == "BEGIN:VCALENDAR" and lines[-1] == "END:VCALENDAR"
    stack: list[str] = []
    events: list[dict] = []
    current: dict | None = None
    alarm: dict | None = None
    header: dict = {}
    for line in lines:
        name, _, value = line.partition(":")
        assert _ and name, f"not a content line: {line!r}"
        if name == "BEGIN":
            stack.append(value)
            if value == "VEVENT":
                current = {}
            elif value == "VALARM":
                alarm = {}
        elif name == "END":
            assert stack.pop() == value, "mismatched BEGIN/END"
            if value == "VEVENT":
                events.append(current)
                current = None
            elif value == "VALARM":
                current["VALARM"] = alarm
                alarm = None
        elif alarm is not None:
            alarm[name] = value
        elif current is not None:
            current[name] = value
        else:
            header[name] = value
    assert stack == [], "unclosed component"
    assert header["VERSION"] == "2.0" and header["PRODID"]
    return events


def unescape(value: str) -> str:
    out, i = [], 0
    while i < len(value):
        if value[i] == "\\":
            i += 1
            out.append("\n" if value[i] in "nN" else value[i])
        else:
            out.append(value[i])
        i += 1
    return "".join(out)


def _interview(**kw):
    app = SimpleNamespace(company=kw.pop("company", "Acme"), title=kw.pop("title", "Engineer"))
    defaults = dict(
        id=7,
        scheduled_at=datetime(2026, 3, 4, 19, 0, tzinfo=UTC),
        timezone="America/New_York",
        duration_minutes=45,
        kind="technical",
        location=None,
        video_link=None,
        notes=None,
        updated_at=datetime(2026, 3, 1, 12, 0),
        application=app,
    )
    defaults.update(kw)
    return SimpleNamespace(**defaults)


NOW = datetime(2026, 3, 2, 8, 30, 15, tzinfo=UTC)


# ---------- .ics ----------
def test_event_has_required_properties():
    raw = ics.build_calendar([_interview()], now=NOW)
    (event,) = parse_calendar(raw)
    assert event["UID"] == "interview-7@apptracker.local"
    assert event["DTSTAMP"] == "20260302T083015Z"
    assert event["DTSTART"] == "20260304T190000Z"
    assert event["DTEND"] == "20260304T194500Z"
    assert unescape(event["SUMMARY"]) == "Technical interview: Acme - Engineer"
    assert event["STATUS"] == "CONFIRMED"


def test_event_has_display_alarm():
    (event,) = parse_calendar(ics.build_calendar([_interview()], now=NOW))
    alarm = event["VALARM"]
    assert alarm["ACTION"] == "DISPLAY"
    assert alarm["TRIGGER"] == "-PT30M"
    assert alarm["DESCRIPTION"], "DISPLAY alarms require a description"


def test_text_is_escaped():
    interview = _interview(
        company="Smith; Jones, & Co",
        title="Back\\slash",
        location="Room 4, Floor 2; HQ",
        notes="Bring ID,\nask about the team; ok?",
    )
    (event,) = parse_calendar(ics.build_calendar([interview], now=NOW))
    assert "Smith\\; Jones\\, & Co" in event["SUMMARY"]
    assert "Back\\\\slash" in event["SUMMARY"]
    assert unescape(event["LOCATION"]) == "Room 4, Floor 2; HQ"
    description = unescape(event["DESCRIPTION"])
    assert "Bring ID,\nask about the team; ok?" in description
    # No bare newline or unescaped separator survives in a TEXT value.
    assert "\n" not in event["DESCRIPTION"]


def test_control_characters_are_dropped():
    assert ics.escape_text("a\x00b\x07c\td") == "abc\td"
    assert ics.escape_text("line1\r\nline2\rline3") == "line1\\nline2\\nline3"


def test_long_lines_fold_without_splitting_characters():
    notes = "é" * 200 + " " + "日本語" * 40 + " plain " * 30
    raw = ics.build_calendar([_interview(notes=notes)], now=NOW)
    (event,) = parse_calendar(raw)  # asserts every physical line <= 75 octets
    assert unescape(event["DESCRIPTION"]).endswith(notes)
    assert "\r\n " in raw, "the long description must have been folded"
    # Round trip: each physical line is valid UTF-8 on its own.
    for line in raw.split("\r\n"):
        line.encode("utf-8").decode("utf-8")


def test_fold_line_limits_every_line_to_75_octets():
    folded = ics.fold_line("X:" + "😀" * 100)
    for part in folded.split("\r\n"):
        assert len(part.encode("utf-8")) <= 75
    assert folded.replace("\r\n ", "") == "X:" + "😀" * 100
    assert ics.fold_line("short") == "short"


def test_url_and_location_use_video_link():
    link = "https://acme.zoom.us/j/123?pwd=abc"
    (event,) = parse_calendar(ics.build_calendar([_interview(video_link=link)], now=NOW))
    assert event["URL"] == link
    assert event["LOCATION"] == link  # nothing better to show
    assert f"Join: {link}" in unescape(event["DESCRIPTION"])

    both = _interview(video_link=link, location="HQ")
    (event,) = parse_calendar(ics.build_calendar([both], now=NOW))
    assert event["LOCATION"] == "HQ"


def test_calendar_with_several_events_and_none():
    interviews = [_interview(id=1), _interview(id=2)]
    events = parse_calendar(ics.build_calendar(interviews, now=NOW))
    assert [e["UID"] for e in events] == [
        "interview-1@apptracker.local",
        "interview-2@apptracker.local",
    ]
    assert parse_calendar(ics.build_calendar([], now=NOW)) == []


def test_naive_datetimes_are_rejected():
    with pytest.raises(ValueError):
        ics.format_utc(datetime(2026, 3, 4, 19, 0))


@pytest.mark.parametrize(
    "zone, scheduled_utc, expected_local",
    [
        # New York is UTC-5 before 2026-03-08 and UTC-4 after it.
        ("America/New_York", datetime(2026, 3, 4, 19, 0, tzinfo=UTC), "14:00 EST"),
        ("America/New_York", datetime(2026, 3, 9, 18, 0, tzinfo=UTC), "14:00 EDT"),
        ("Europe/London", datetime(2026, 7, 1, 13, 0, tzinfo=UTC), "14:00 BST"),
        ("Asia/Kolkata", datetime(2026, 3, 4, 8, 30, tzinfo=UTC), "14:00 IST"),
    ],
)
def test_description_states_local_time_in_the_interview_zone(zone, scheduled_utc, expected_local):
    interview = _interview(timezone=zone, scheduled_at=scheduled_utc)
    (event,) = parse_calendar(ics.build_calendar([interview], now=NOW))
    assert expected_local in unescape(event["DESCRIPTION"])


def test_unknown_stored_zone_falls_back_to_utc():
    interview = _interview(timezone="Not/AZone")
    (event,) = parse_calendar(ics.build_calendar([interview], now=NOW))
    assert "UTC" in unescape(event["DESCRIPTION"])


# ---------- DST / timezone resolution ----------
def test_resolve_local_around_spring_forward():
    # US clocks jump 02:00 -> 03:00 on 2026-03-08.
    before = resolve_local(datetime(2026, 3, 7, 14, 0), "America/New_York")
    after = resolve_local(datetime(2026, 3, 9, 14, 0), "America/New_York")
    assert before == datetime(2026, 3, 7, 19, 0, tzinfo=UTC)  # EST, UTC-5
    assert after == datetime(2026, 3, 9, 18, 0, tzinfo=UTC)  # EDT, UTC-4
    assert after - before == timedelta(days=2) - timedelta(hours=1)


def test_resolve_local_in_the_nonexistent_spring_hour():
    # 02:30 never happens on 2026-03-08; the pre-change offset (UTC-5) is used.
    got = resolve_local(datetime(2026, 3, 8, 2, 30), "America/New_York")
    assert got == datetime(2026, 3, 8, 7, 30, tzinfo=UTC)


def test_resolve_local_in_the_repeated_fall_hour_takes_the_first():
    # 01:30 happens twice on 2026-11-01; the first is still EDT (UTC-4).
    got = resolve_local(datetime(2026, 11, 1, 1, 30), "America/New_York")
    assert got == datetime(2026, 11, 1, 5, 30, tzinfo=UTC)


def test_resolve_local_southern_hemisphere_and_half_hour_zones():
    # Sydney is UTC+11 in January (summer) and UTC+10 in July.
    assert resolve_local(datetime(2026, 1, 15, 9, 0), "Australia/Sydney") == datetime(
        2026, 1, 14, 22, 0, tzinfo=UTC
    )
    assert resolve_local(datetime(2026, 7, 15, 9, 0), "Australia/Sydney") == datetime(
        2026, 7, 14, 23, 0, tzinfo=UTC
    )
    assert resolve_local(datetime(2026, 3, 4, 14, 0), "Asia/Kolkata") == datetime(
        2026, 3, 4, 8, 30, tzinfo=UTC
    )


def test_valid_timezone():
    assert valid_timezone("America/New_York") and valid_timezone("UTC")
    assert not valid_timezone("Mars/Olympus") and not valid_timezone("../etc/passwd")
    assert not valid_timezone("")


# ---------- Extraction ----------
REF = datetime(2026, 3, 1, 9, 0)


def _one(text, ref=REF):
    found = extract_proposed_times(text, ref)
    assert len(found) == 1, found
    return found[0]


def test_extract_full_date_time_zone():
    p = _one("Could you do Tuesday, March 4, 2026 at 2:00 PM EST?")
    assert p.local == datetime(2026, 3, 4, 14, 0)
    assert p.timezone == "America/New_York"
    assert p.scheduled_at == datetime(2026, 3, 4, 19, 0, tzinfo=UTC)


def test_extract_abbreviation_follows_dst_of_the_date():
    winter = _one("Jan 14, 2026 at 10am ET")
    summer = _one("Jul 14, 2026 at 10am ET")
    assert winter.scheduled_at == datetime(2026, 1, 14, 15, 0, tzinfo=UTC)
    assert summer.scheduled_at == datetime(2026, 7, 14, 14, 0, tzinfo=UTC)


def test_extract_across_the_spring_forward_weekend():
    sat = _one("Saturday, March 7, 2026 at 11:00 AM PT")
    mon = _one("Monday, March 9, 2026 at 11:00 AM PT")
    assert sat.scheduled_at == datetime(2026, 3, 7, 19, 0, tzinfo=UTC)
    assert mon.scheduled_at == datetime(2026, 3, 9, 18, 0, tzinfo=UTC)


def test_extract_range_gives_duration_and_shared_meridiem():
    p = _one("March 10 from 2:00 - 3:00 PM Pacific Time")
    assert p.local == datetime(2026, 3, 10, 14, 0)
    assert p.duration_minutes == 60
    assert p.timezone == "America/Los_Angeles"

    p = _one("March 10 at 11:00 AM - 11:45 AM CT")
    assert p.duration_minutes == 45
    p = _one("March 10, 11:00-12:00 PM CT")  # 11 AM to noon, not 11 PM
    assert p.local == datetime(2026, 3, 10, 11, 0)
    assert p.duration_minutes == 60


def test_extract_without_zone_leaves_it_unset():
    p = _one("How about March 12 at 3pm?")
    assert p.timezone is None and p.scheduled_at is None
    assert p.local == datetime(2026, 3, 12, 15, 0)


def test_extract_numeric_and_iso_dates_and_24h_times():
    assert _one("3/11/2026 14:30 UTC").local == datetime(2026, 3, 11, 14, 30)
    assert _one("2026-03-11 14:30 America/Chicago").timezone == "America/Chicago"
    assert _one("25/12/2026 09:00 GMT").local == datetime(2026, 12, 25, 9, 0)


def test_extract_fixed_offsets():
    p = _one("March 11 at 14:30 UTC+2")
    assert p.timezone == "Etc/GMT-2"
    assert p.scheduled_at == datetime(2026, 3, 11, 12, 30, tzinfo=UTC)
    assert _one("March 11 at 14:30 GMT-5").scheduled_at == datetime(
        2026, 3, 11, 19, 30, tzinfo=UTC
    )
    # No IANA name exists for a part-hour offset, so the zone is left for the user.
    assert _one("March 11 at 14:30 UTC+5:30").timezone is None


def test_extract_time_before_date_and_multiple_options():
    found = extract_proposed_times("2:00 PM ET on Mar 12th, or 4pm PT on March 13", REF)
    assert [(p.local, p.timezone) for p in found] == [
        (datetime(2026, 3, 12, 14, 0), "America/New_York"),
        (datetime(2026, 3, 13, 16, 0), "America/Los_Angeles"),
    ]


def test_extract_year_inferred_from_email_date():
    # Sent in late December: "January 5" means next year.
    p = _one("January 5 at 10:00 AM ET", ref=datetime(2026, 12, 20))
    assert p.local.year == 2027
    # "Today"-ish dates stay in the current year.
    assert _one("March 1 at 10:00 AM ET").local.year == 2026


def test_extract_ignores_non_times():
    for text in [
        "Your verification code is 12:34",
        "Call me at 555-1234 on the 5th",
        "Posted March 4",
        "March 4 at 3",
        "February 30 at 3pm",
        "Version 2026-13-45 14:00",
        "",
    ]:
        assert extract_proposed_times(text, REF) == [], text


def test_extract_deduplicates_and_caps():
    text = "March 4 at 2pm ET. Again: March 4 at 2pm ET."
    assert len(extract_proposed_times(text, REF)) == 1
    many = " ".join(f"March {d} at 2pm ET." for d in range(1, 20))
    assert len(extract_proposed_times(many, REF)) == 5


def test_extract_video_link():
    body = "Join here: https://us02web.zoom.us/j/123456?pwd=abc. See you!"
    assert extract_video_link(body) == "https://us02web.zoom.us/j/123456?pwd=abc"
    assert extract_video_link("<https://meet.google.com/abc-defg-hij>") == (
        "https://meet.google.com/abc-defg-hij"
    )
    assert extract_video_link("https://teams.microsoft.com/l/meetup-join/x") is not None
    assert extract_video_link("https://example.com/zoom.us/j/1") is None
    assert extract_video_link("https://evilzoom.us/j/1") is None
    assert extract_video_link("no links here") is None


def test_looks_like_interview():
    assert looks_like_interview("We'd like to schedule an interview")
    assert not looks_like_interview("Your order ships March 4 at 2pm")
    assert not looks_like_interview(
        "Unfortunately we will not be moving forward. Our interview slots fill by March 4"
    )
