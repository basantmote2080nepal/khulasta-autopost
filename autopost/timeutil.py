"""Time parsing. Times without an offset are read in the settings time zone (Nepal)."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

# "publish_at: now" means "as soon as possible"; this sorts before any real time.
NOW = datetime(1970, 1, 1, tzinfo=timezone.utc)


def parse_when(value, tz: ZoneInfo) -> datetime:
    """Parse a publish time.

    Accepts "now", "2026-12-15 18:00" (read in `tz`), or a full ISO time
    with an offset such as "2026-12-15T18:00:00+05:45".
    """
    if value is None or str(value).strip() == "":
        raise ValueError("publish_at is missing (example: publish_at: \"2026-12-15 18:00\")")
    text = str(value).strip()
    if text.lower() in ("now", "asap"):
        return NOW
    if len(text) <= 10:
        raise ValueError(f"publish_at {text!r} needs a time as well, for example \"{text} 18:00\"")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(
            f"publish_at {text!r} is not a date and time like \"2026-12-15 18:00\""
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed


def parse_stamp(value) -> datetime | None:
    """Parse a timestamp written by this tool (ISO with offset); None if unreadable."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def stamp(dt: datetime, tz: ZoneInfo) -> str:
    """Timestamp for status files, in local time with offset."""
    return dt.astimezone(tz).isoformat(timespec="seconds")


def human(dt: datetime, tz: ZoneInfo) -> str:
    if dt == NOW:
        return "as soon as possible"
    return dt.astimezone(tz).strftime("%Y-%m-%d %H:%M")
