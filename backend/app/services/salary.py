"""Best-effort parsing of the free-text salary field into annual USD numbers.

Handles things like "$120k-$150k", "120,000 - 150,000 USD", "$45/hr",
"$8,000 per month", "150K+", "up to $200k". Anything ambiguous or in a
non-USD currency returns None so callers can report it as unparseable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

HOURS_PER_YEAR = 2080
PERIOD_MULTIPLIER = {"hour": HOURS_PER_YEAR, "week": 52, "month": 12, "year": 1}

# Annualized values outside this band are almost certainly mis-parses.
MIN_ANNUAL = 10_000
MAX_ANNUAL = 2_000_000

_NON_USD = re.compile(
    r"[€£¥₹]|\b(?:eur|euros?|gbp|pounds?|cad|aud|inr|jpy|chf|sek|nok|dkk|rmb|cny)\b"
    r"|\b(?:c|ca|a|au)\$"
)
_PERIOD_PATTERNS = [
    ("hour", re.compile(r"/\s*h(?:ou)?r\b|/\s*h\b|\bper\s+hour\b|\bhourly\b|\ban\s+hour\b|\bp/?h\b")),
    ("week", re.compile(r"/\s*w(?:ee)?k\b|\bper\s+week\b|\bweekly\b|\ba\s+week\b")),
    ("month", re.compile(r"/\s*mo(?:nth)?\b|\bper\s+month\b|\bmonthly\b|\ba\s+month\b")),
    (
        "year",
        re.compile(
            r"/\s*y(?:ea)?r\b|/\s*annum\b|\bper\s+(?:year|annum)\b|\bannual(?:ly)?\b"
            r"|\ba\s+year\b|\byearly\b|\bp\.?a\.?\b"
        ),
    ),
]
# Optional "$", a number (commas allowed), optional k/m suffix.
_NUMBER = re.compile(r"(\$)?\s*(\d+(?:,\d{3})*(?:\.\d+)?)(?!\d)\s*(?:(k|m)\b)?")
_YEAR = re.compile(r"(?:19|20)\d{2}")
_RANGE_SEP = re.compile(r"\s*(?:-|–|—|to)\s*")


@dataclass(frozen=True)
class ParsedSalary:
    low: float  # annual USD
    high: float  # annual USD
    period: str  # period the text was quoted in: hour / week / month / year

    @property
    def midpoint(self) -> float:
        return (self.low + self.high) / 2


def _detect_period(text: str) -> str | None:
    for period, pattern in _PERIOD_PATTERNS:
        if pattern.search(text):
            return period
    return None


def parse_salary(raw: str | None) -> ParsedSalary | None:
    """Parse a salary string into annual USD. Returns None if not parseable."""
    if not raw or not raw.strip():
        return None
    text = raw.strip().lower()
    if _NON_USD.search(text):
        return None

    matches = list(_NUMBER.finditer(text))
    # Prefer dollar-marked amounts so years / headcounts in the text are ignored.
    if any(m.group(1) for m in matches):
        kept: list[re.Match[str]] = []
        for m in matches:
            # Keep "$120k-150k" upper bounds that drop the "$".
            joined = bool(kept) and _RANGE_SEP.fullmatch(text[kept[-1].end() : m.start()])
            if m.group(1) or joined:
                kept.append(m)
        matches = kept
    else:
        # Drop bare years ("2025 new grad, 120k") when other numbers remain.
        non_years = [
            m for m in matches if m.group(3) or not _YEAR.fullmatch(m.group(2))
        ]
        if non_years:
            matches = non_years
    if not matches:
        return None
    matches = matches[:2]

    values: list[float] = []
    suffixes: list[str | None] = []
    for m in matches:
        values.append(float(m.group(2).replace(",", "")))
        suffixes.append(m.group(3).lower() if m.group(3) else None)
    # "120-150k": the suffix on the upper bound applies to the lower bound too.
    if len(values) == 2 and suffixes[0] is None and suffixes[1] and values[0] < 1000:
        suffixes[0] = suffixes[1]
    for i, suffix in enumerate(suffixes):
        if suffix == "k":
            values[i] *= 1_000
        elif suffix == "m":
            values[i] *= 1_000_000

    period = _detect_period(text)
    if period is None:
        if any(suffixes) or max(values) >= 10_000:
            period = "year"
        elif max(values) < 200:
            period = "hour"
        else:
            # e.g. "$500" or "5000": could be weekly, monthly or a typo.
            return None

    multiplier = PERIOD_MULTIPLIER[period]
    annual = sorted(v * multiplier for v in values)
    low, high = annual[0], annual[-1]
    if low < MIN_ANNUAL or high > MAX_ANNUAL:
        return None
    return ParsedSalary(low=low, high=high, period=period)
