"""Business-day helpers (FR-322).

"Today" and "yesterday" are evaluated in the configured business timezone, never in the
server's or the browser's. Used by later phases (dashboards, carry-over).
"""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.core.config import settings


def _business_tz() -> ZoneInfo:
    return ZoneInfo(settings.BUSINESS_TIMEZONE)


def to_business_date(value: datetime) -> date:
    """Return the business-timezone calendar date of an aware datetime."""
    if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
        raise ValueError("to_business_date requires a timezone-aware datetime")
    return value.astimezone(_business_tz()).date()


def business_today(now: datetime | None = None) -> date:
    """Today's date in the business timezone. `now` can be injected for tests."""
    return to_business_date(now if now is not None else datetime.now(timezone.utc))


def business_yesterday(now: datetime | None = None) -> date:
    """Yesterday's date in the business timezone."""
    return business_today(now) - timedelta(days=1)
