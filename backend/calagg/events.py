"""Turns iCalendar data into a flat, merged list of events for a date range."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import icalendar
import recurring_ical_events


def _local(value: datetime, tz: ZoneInfo) -> datetime:
    # A time without a zone means "local time wherever you are".
    return value.replace(tzinfo=tz) if value.tzinfo is None else value.astimezone(tz)


def expand(
    calendar: icalendar.Calendar, calendar_id: str, start: date, end: date, tz: ZoneInfo
) -> list[dict]:
    """Every occurrence that touches a day in [start, end), repeats included."""
    window = (
        datetime.combine(start, time.min, tz),
        datetime.combine(end, time.min, tz),
    )
    found = []
    for item in recurring_ical_events.of(calendar, skip_bad_series=True).between(*window):
        if str(item.get("STATUS", "")).upper() == "CANCELLED":
            continue
        begins, ends = item.start, item.end
        all_day = not isinstance(begins, datetime)
        if all_day:
            # iCalendar end dates are exclusive.
            first, last = begins, max(begins, ends - timedelta(days=1))
        else:
            begins, ends = _local(begins, tz), _local(ends, tz)
            first = begins.date()
            # Ending at midnight belongs to the day before.
            last = max(first, (ends - timedelta(microseconds=1)).date())
        if last < start or first >= end:
            continue
        found.append(
            {
                "uid": str(item.get("UID", "")),
                "title": str(item.get("SUMMARY", "")).strip() or "Busy",
                "location": str(item.get("LOCATION", "")).strip(),
                "all_day": all_day,
                "start": begins.isoformat(),
                "end": ends.isoformat(),
                "first_day": first.isoformat(),
                "last_day": last.isoformat(),
                "calendars": [calendar_id],
            }
        )
    return found


def merge(events: list[dict]) -> list[dict]:
    """Combine an event that is on several calendars, then sort for display."""
    merged: dict[tuple, dict] = {}
    for number, event in enumerate(events):
        key = (event["uid"] or number, event["start"], event["title"])
        if key in merged:
            known = merged[key]["calendars"]
            known.extend(c for c in event["calendars"] if c not in known)
        else:
            merged[key] = {**event, "calendars": list(event["calendars"])}
    ordered = sorted(
        merged.values(),
        key=lambda e: (e["first_day"], not e["all_day"], e["start"], e["title"]),
    )
    return [
        {"id": str(number), **{k: v for k, v in event.items() if k != "uid"}}
        for number, event in enumerate(ordered)
    ]
