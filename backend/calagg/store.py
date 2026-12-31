"""Downloads calendars on a timer and keeps the last good copy of each."""

import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import icalendar

from .config import Calendar, Config
from .events import expand, merge
from .sources import FeedError, download

log = logging.getLogger("calagg")


def parse(data: bytes) -> icalendar.Calendar:
    if b"BEGIN:VCALENDAR" not in data[:4096]:
        raise FeedError("the link did not return a calendar")
    try:
        return icalendar.Calendar.from_ical(data)
    except Exception as exc:
        raise FeedError(f"calendar could not be read ({type(exc).__name__})") from None


class Store:
    def __init__(self, config: Config, cache_dir: Path | None, fetch=download):
        self.config = config
        self._cache_dir = cache_dir
        self._fetch = fetch
        self._lock = threading.Lock()
        self._parsed: dict[str, icalendar.Calendar] = {}
        self._updated: dict[str, datetime] = {}
        self._errors: dict[str, str] = {}
        self._events: tuple[date, list[dict]] | None = None
        self._wake = threading.Event()
        self._load_cache(config.calendars)

    def reconfigure(self, config: Config) -> None:
        """Switch to new settings, keeping what is already downloaded."""
        with self._lock:
            known = {c.id for c in self.config.calendars}
            kept = {c.id for c in config.calendars}
            dropped = [c for c in self.config.calendars if c.id not in kept]
            self.config = config
            for calendar in dropped:
                for table in (self._parsed, self._updated, self._errors):
                    table.pop(calendar.id, None)
            self._load_cache([c for c in config.calendars if c.id not in known])
            self._events = None
        if self._cache_dir:
            for calendar in dropped:
                self._cache_path(calendar).unlink(missing_ok=True)
        self._wake.set()

    def _cache_path(self, calendar: Calendar) -> Path:
        # The id comes from the link, so a new link never shows the old calendar.
        return self._cache_dir / f"{calendar.id}.ics"

    def _load_cache(self, calendars) -> None:
        if not self._cache_dir:
            return
        self._cache_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        for calendar in calendars:
            path = self._cache_path(calendar)
            try:
                self._parsed[calendar.id] = parse(path.read_bytes())
                self._updated[calendar.id] = datetime.fromtimestamp(
                    path.stat().st_mtime, timezone.utc
                )
            except FileNotFoundError:
                pass
            except (OSError, FeedError) as exc:
                log.warning("%s: ignoring saved copy (%s)", calendar.name, type(exc).__name__)

    def _save_cache(self, calendar: Calendar, data: bytes) -> None:
        if not self._cache_dir:
            return
        path = self._cache_path(calendar)
        temporary = path.with_suffix(".tmp")
        try:
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
            temporary.replace(path)
        except OSError as exc:
            log.warning("%s: could not save a copy (%s)", calendar.name, type(exc).__name__)

    def refresh(self) -> None:
        # Side by side, so one slow account doesn't hold up the rest.
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(self._refresh_one, self.config.calendars))

    def _refresh_one(self, calendar: Calendar) -> None:
        try:
            data = self._fetch(calendar)
            parsed = parse(data)
        except Exception as exc:  # one bad calendar must not affect the others
            reason = str(exc) if isinstance(exc, FeedError) else f"unexpected {type(exc).__name__}"
            log.warning("%s: %s; keeping the last good copy", calendar.name, reason)
            with self._lock:
                if calendar in self.config.calendars:
                    self._errors[calendar.id] = reason
            return
        with self._lock:
            if calendar.id not in {c.id for c in self.config.calendars}:
                return  # removed while it was downloading
            self._save_cache(calendar, data)
            self._parsed[calendar.id] = parsed
            self._updated[calendar.id] = datetime.now(timezone.utc)
            self._errors.pop(calendar.id, None)
            self._events = None

    def run_forever(self, check_settings=lambda: None) -> None:
        due = 0.0
        while True:
            try:
                check_settings()
                if self._wake.is_set() or time.monotonic() >= due:
                    self._wake.clear()
                    self.refresh()
                    due = time.monotonic() + self.config.refresh_minutes * 60
            except Exception as exc:  # the display must outlive any one bad refresh
                log.error("refresh failed (%s)", type(exc).__name__)
                due = time.monotonic() + 60
            self._wake.wait(5)

    def snapshot(self, now: datetime | None = None) -> dict:
        with self._lock:
            return self._snapshot(now)

    def _snapshot(self, now: datetime | None) -> dict:
        tz = self.config.timezone
        today = (now or datetime.now(tz)).astimezone(tz).date()
        since_start = today.weekday() if self.config.week_start == "monday" else today.isoweekday() % 7
        start = today - timedelta(days=since_start)
        days = self.config.weeks * 7
        if self._events is None or self._events[0] != start:
            collected = []
            for calendar in self.config.calendars:
                if calendar.id not in self._parsed:
                    continue
                try:
                    collected += expand(
                        self._parsed[calendar.id], calendar.id, start,
                        start + timedelta(days=days), tz,
                    )
                except Exception as exc:
                    log.error("%s: could not list events (%s)", calendar.name, type(exc).__name__)
                    self._errors[calendar.id] = "events could not be read"
            self._events = (start, merge(collected))
        return {
            "timezone": tz.key,
            "start": start.isoformat(),
            "days": days,
            "calendars": [
                {
                    "id": c.id,
                    "name": c.name,
                    "color": c.color,
                    "updated": self._updated[c.id].isoformat() if c.id in self._updated else None,
                    "error": self._errors.get(c.id),
                }
                for c in self.config.calendars
            ],
            "events": self._events[1],
        }
