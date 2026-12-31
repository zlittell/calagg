"""Made-up calendars, so the display can be tried without any real links."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

DEMO_CONFIG = """\
# A temporary copy for the demo. Changes are lost when it stops.
timezone = "America/New_York"

[[calendars]]
name = "Alex"
url = "demo:alex"

[[calendars]]
name = "Sam"
url = "demo:sam"

[[calendars]]
name = "Family"
url = "demo:family"

[[calendars]]
name = "School"
url = "demo:school"
"""

# calendar: (title, days from this week's Sunday, start hour or None, hours or days, repeat, place)
_EVENTS = {
    "alex": [
        ("Team standup", 1, 9, 0.5, "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR", ""),
        ("Gym", 2, 18, 1, "FREQ=WEEKLY;BYDAY=TU,TH", ""),
        ("Dentist", 11, 14.5, 1, "", "Main St Dental"),
        ("Work trip", 16, None, 3, "", "Chicago"),
    ],
    "sam": [
        ("Yoga", 1, 17.5, 1, "FREQ=WEEKLY;BYDAY=MO,WE", ""),
        ("Book club", 5, 19.5, 2, "FREQ=WEEKLY;INTERVAL=2", "Priya's house"),
        ("Haircut", 10, 12, 1, "", ""),
    ],
    "family": [
        ("Trash and recycling", 4, None, 1, "FREQ=WEEKLY", ""),
        ("Dinner with grandparents", 4, 18, 2, "", "Their place"),
        ("Farmers market", 6, 9, 1.5, "FREQ=WEEKLY", ""),
        ("Camping weekend", 19, None, 3, "", "Pine Lake"),
    ],
    "school": [
        ("Swim lessons", 3, 16, 1, "FREQ=WEEKLY", "Community pool"),
        ("No school", 8, None, 1, "", ""),
        ("Parent-teacher night", 12, 18.5, 1.5, "", "Room 14"),
    ],
}


def demo_events(who: str) -> bytes:
    now = datetime.now(ZoneInfo("America/New_York")).replace(tzinfo=None)
    sunday = datetime(now.year, now.month, now.day) - timedelta(days=now.isoweekday() % 7)
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//CalAgg//Demo//EN"]
    for number, (title, day, hour, length, repeat, place) in enumerate(_EVENTS.get(who, [])):
        begins = sunday + timedelta(days=day, hours=hour or 0)
        lines += ["BEGIN:VEVENT", f"UID:{who}-{number}", f"SUMMARY:{title}", f"LOCATION:{place}"]
        if hour is None:
            lines += [
                f"DTSTART;VALUE=DATE:{begins:%Y%m%d}",
                f"DTEND;VALUE=DATE:{begins + timedelta(days=length):%Y%m%d}",
            ]
        else:
            lines += [
                f"DTSTART:{begins:%Y%m%dT%H%M%S}",
                f"DTEND:{begins + timedelta(hours=length):%Y%m%dT%H%M%S}",
            ]
        if repeat:
            lines.append(f"RRULE:{repeat}")
        lines.append("END:VEVENT")
    return "\r\n".join([*lines, "END:VCALENDAR", ""]).encode()
