import pytest

from app.services.salary import parse_salary


@pytest.mark.parametrize(
    ("raw", "low", "high", "period"),
    [
        ("$120k-$150k", 120_000, 150_000, "year"),
        ("$120k - 150k", 120_000, 150_000, "year"),
        ("120-150K", 120_000, 150_000, "year"),
        ("$120k to $150k", 120_000, 150_000, "year"),
        ("120,000 - 150,000 USD", 120_000, 150_000, "year"),
        ("USD 130K", 130_000, 130_000, "year"),
        ("$95,000.00/yr", 95_000, 95_000, "year"),
        ("$150k - $120k", 120_000, 150_000, "year"),  # reversed range
        ("150K+", 150_000, 150_000, "year"),
        ("up to $200k", 200_000, 200_000, "year"),
        ("$1.2M", 1_200_000, 1_200_000, "year"),
        ("100000", 100_000, 100_000, "year"),
        ("$45/hr", 45 * 2080, 45 * 2080, "hour"),
        ("45hr", 45 * 2080, 45 * 2080, "hour"),
        ("$40 - $50 an hour", 40 * 2080, 50 * 2080, "hour"),
        ("$40-50 per hour", 40 * 2080, 50 * 2080, "hour"),
        ("30", 30 * 2080, 30 * 2080, "hour"),  # bare small number: hourly
        ("$8,000 per month", 96_000, 96_000, "month"),
        ("$2,500/week", 130_000, 130_000, "week"),
        ("2025 new grad, 120k", 120_000, 120_000, "year"),  # year ignored
        ("$120k base, 401k match", 120_000, 120_000, "year"),
    ],
)
def test_parse_salary(raw, low, high, period):
    parsed = parse_salary(raw)
    assert parsed is not None, raw
    assert parsed.low == low
    assert parsed.high == high
    assert parsed.period == period
    assert parsed.midpoint == (low + high) / 2


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "",
        "   ",
        "Competitive",
        "DOE",
        "€50k",
        "£60,000",
        "CA$100k",
        "90,000 EUR",
        "$500",  # ambiguous period
        "$3",  # annualizes below the sanity floor
        "$50M",  # above the sanity ceiling
    ],
)
def test_parse_salary_unparseable(raw):
    assert parse_salary(raw) is None
