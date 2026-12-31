from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
import requests

from calagg.config import Calendar, Config, ConfigError, parse_config
from calagg.events import expand, merge
from calagg.sources import FeedError, download
from calagg.store import Store, parse

NY = ZoneInfo("America/New_York")
SECRET = "https://example.invalid/private-token/basic.ics"


def ics(*events: str) -> bytes:
    body = "".join(f"BEGIN:VEVENT\n{e.strip()}\nEND:VEVENT\n" for e in events)
    text = f"BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:test\n{body}END:VCALENDAR\n"
    return text.replace("\n", "\r\n").encode()


def listed(data: bytes, start: date, end: date, calendar_id="cal1"):
    return expand(parse(data), calendar_id, start, end, NY)


def make_store(fetch, tmp_path):
    return Store(Config(NY, (Calendar("cal1", "Mine", "#000000", SECRET),)), tmp_path, fetch)


def test_weekly_event_keeps_local_time_across_dst():
    data = ics("UID:a\nSUMMARY:Run\nDTSTART;TZID=America/New_York:20260302T090000\n"
               "DTEND;TZID=America/New_York:20260302T100000\nRRULE:FREQ=WEEKLY")
    starts = [e["start"] for e in listed(data, date(2026, 3, 1), date(2026, 3, 15))]
    assert starts == ["2026-03-02T09:00:00-05:00", "2026-03-09T09:00:00-04:00"]


def test_utc_event_lands_on_local_day():
    data = ics("UID:a\nSUMMARY:Late\nDTSTART:20260611T013000Z\nDTEND:20260611T023000Z")
    [event] = listed(data, date(2026, 6, 10), date(2026, 6, 11))
    assert event["first_day"] == event["last_day"] == "2026-06-10"


def test_outlook_windows_timezone_name():
    data = ics("UID:a\nSUMMARY:Call\nDTSTART;TZID=Pacific Standard Time:20260610T090000\n"
               "DTEND;TZID=Pacific Standard Time:20260610T093000")
    [event] = listed(data, date(2026, 6, 10), date(2026, 6, 11))
    assert event["start"] == "2026-06-10T12:00:00-04:00"


def test_all_day_end_is_exclusive():
    data = ics("UID:a\nSUMMARY:Trip\nDTSTART;VALUE=DATE:20260605\nDTEND;VALUE=DATE:20260608")
    [event] = listed(data, date(2026, 6, 1), date(2026, 6, 30))
    assert (event["first_day"], event["last_day"]) == ("2026-06-05", "2026-06-07")
    assert listed(data, date(2026, 6, 8), date(2026, 6, 9)) == []


def test_event_ending_at_midnight_stays_on_its_day():
    data = ics("UID:a\nSUMMARY:Party\nDTSTART:20260605T200000\nDTEND:20260606T000000")
    [event] = listed(data, date(2026, 6, 1), date(2026, 6, 30))
    assert event["last_day"] == "2026-06-05"


def test_moved_deleted_and_cancelled_occurrences():
    data = ics(
        "UID:a\nSUMMARY:Class\nDTSTART:20260601T100000\nDTEND:20260601T110000\n"
        "RRULE:FREQ=DAILY;COUNT=3\nEXDATE:20260602T100000",
        "UID:a\nSUMMARY:Class\nRECURRENCE-ID:20260603T100000\nDTSTART:20260603T150000\nDTEND:20260603T160000",
        "UID:b\nSUMMARY:Off\nSTATUS:CANCELLED\nDTSTART:20260601T100000\nDTEND:20260601T110000",
    )
    starts = sorted(e["start"][:16] for e in listed(data, date(2026, 6, 1), date(2026, 6, 8)))
    assert starts == ["2026-06-01T10:00", "2026-06-03T15:00"]


def test_same_event_on_two_calendars_shows_once():
    data = ics("UID:a\nSUMMARY:Dinner\nDTSTART:20260605T180000\nDTEND:20260605T190000")
    window = date(2026, 6, 1), date(2026, 6, 30)
    [event] = merge(listed(data, *window) + listed(data, *window, "cal2"))
    assert event["calendars"] == ["cal1", "cal2"]
    assert "uid" not in event


def test_failed_refresh_and_restart_keep_last_good_copy(tmp_path):
    good = ics("UID:a\nSUMMARY:Dinner\nDTSTART:20260605T180000\nDTEND:20260605T190000")
    now = datetime(2026, 6, 5, 12, tzinfo=NY)

    def offline(_):
        raise FeedError("ConnectionError")

    make_store(lambda _: good, tmp_path).refresh()
    restarted = make_store(offline, tmp_path)
    restarted.refresh()
    snapshot = restarted.snapshot(now)
    assert snapshot["start"] == "2026-05-31"  # the Sunday before
    assert [e["title"] for e in snapshot["events"]] == ["Dinner"]
    assert snapshot["calendars"][0]["error"] == "ConnectionError"
    assert "private-token" not in str(snapshot)


def test_login_page_is_not_a_calendar(tmp_path):
    store = make_store(lambda _: b"<html>Sign in</html>", tmp_path)
    store.refresh()
    assert "did not return a calendar" in store.snapshot()["calendars"][0]["error"]


def test_download_errors_never_contain_the_url(monkeypatch):
    def fail(*args, **kwargs):
        raise requests.ConnectionError(f"cannot reach {SECRET}")

    monkeypatch.setattr(requests, "request", fail)
    calendar = Calendar("cal1", "Mine", "#000000", SECRET)
    with pytest.raises(FeedError) as caught:
        download(calendar)
    assert "private-token" not in str(caught.value)
    assert "private-token" not in repr(calendar)


def test_config_accepts_webcal_and_rejects_mistakes():
    entry = {"name": "Mine", "url": "webcal://example.com/a.ics"}
    assert parse_config({"timezone": "UTC", "calendars": [entry]}).calendars[0].url.startswith("https://")
    for bad in ({"timezone": "Nowhere/Land", "calendars": [entry]}, {"calendars": [entry, entry]},
                {"timezone": "UTC", "calendars": [{"name": "x", "url": "a.ics"}]}):
        with pytest.raises(ConfigError):
            parse_config(bad)
