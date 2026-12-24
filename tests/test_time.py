"""FR-322: business-day helpers in Asia/Kolkata (UTC+05:30)."""

from datetime import date, datetime, timezone

import pytest

from app.core.time import business_today, business_yesterday, to_business_date


def utc(*args) -> datetime:
    return datetime(*args, tzinfo=timezone.utc)


def test_day_boundary_in_business_timezone():
    # 18:29:59 UTC is 23:59:59 IST (still the 24th); one second later it is the 25th.
    assert business_today(utc(2026, 12, 24, 18, 29, 59)) == date(2026, 12, 24)
    assert business_today(utc(2026, 12, 24, 18, 30, 0)) == date(2026, 12, 25)
    assert business_yesterday(utc(2026, 12, 24, 18, 30, 0)) == date(2026, 12, 24)


def test_business_date_can_differ_from_utc_date():
    now = utc(2026, 12, 24, 20, 0, 0)
    assert now.date() == date(2026, 12, 24)
    assert business_today(now) == date(2026, 12, 25)
    assert business_yesterday(now) == date(2026, 12, 24)


def test_to_business_date_converts_aware_datetimes():
    assert to_business_date(utc(2026, 1, 1, 0, 0, 0)) == date(2026, 1, 1)
    assert to_business_date(utc(2026, 12, 31, 19, 0, 0)) == date(2027, 1, 1)


def test_to_business_date_rejects_naive_datetimes():
    with pytest.raises(ValueError):
        to_business_date(datetime(2026, 12, 24, 12, 0, 0))


def test_business_yesterday_crosses_month_boundary():
    assert business_yesterday(utc(2026, 12, 31, 19, 0, 0)) == date(2026, 12, 31)
