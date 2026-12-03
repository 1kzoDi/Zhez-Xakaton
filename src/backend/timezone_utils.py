"""Timezone utilities for displaying Yellow Line Guard data in Asia/Almaty (UTC+5)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_TIMEZONE_NAME = "Asia/Almaty"


def get_display_tz(tz_name: str = DEFAULT_TIMEZONE_NAME) -> tzinfo:
    """Return ZoneInfo for Asia/Almaty, falling back to fixed UTC+5 if tzdata is absent."""
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=5), name=tz_name)


def to_almaty(dt: datetime | None, tz_name: str = DEFAULT_TIMEZONE_NAME) -> datetime | None:
    """Convert an aware (or naive-UTC) datetime to Asia/Almaty timezone."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(get_display_tz(tz_name))


def format_almaty_date(dt: datetime | None, tz_name: str = DEFAULT_TIMEZONE_NAME) -> str:
    local = to_almaty(dt, tz_name)
    return local.strftime("%Y-%m-%d") if local else "—"


def format_almaty_time(dt: datetime | None, tz_name: str = DEFAULT_TIMEZONE_NAME) -> str:
    local = to_almaty(dt, tz_name)
    return local.strftime("%H:%M:%S") if local else "—"


def format_almaty_datetime(dt: datetime | None, tz_name: str = DEFAULT_TIMEZONE_NAME) -> str:
    local = to_almaty(dt, tz_name)
    return local.strftime("%d.%m.%Y %H:%M:%S (Asia/Almaty)") if local else "—"
