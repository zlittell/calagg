"""Read-only iCloud access over CalDAV, using an app-specific password."""

from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin
from xml.etree import ElementTree

import icalendar

from .config import Account, Calendar, calendar_id, is_icloud
from .sources import FeedError, send

START = "https://caldav.icloud.com/"
DAV = "{DAV:}"
CAL = "{urn:ietf:params:xml:ns:caldav}"
APPLE = "{http://apple.com/ns/ical/}"
XMLNS = 'xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav" xmlns:a="http://apple.com/ns/ical/"'


class SignInError(FeedError):
    pass


def _ask(account: Account, method: str, url: str, body: str, depth: str) -> tuple[str, ElementTree.Element]:
    """Send one CalDAV request; returns the final URL and the parsed answer."""
    for _ in range(4):
        if not is_icloud(url):
            raise FeedError("iCloud pointed to an unexpected address")
        response, data = send(
            method,
            url,
            data=body.encode(),
            headers={"Content-Type": "application/xml; charset=utf-8", "Depth": depth},
            auth=(account.username.encode(), account.password.encode()),
            allow_redirects=False,  # each address is checked before the password goes to it
        )
        if response.status_code in (301, 302, 307, 308) and "Location" in response.headers:
            url = urljoin(url, response.headers["Location"])
            continue
        if response.status_code in (401, 403):
            raise SignInError("Apple didn't accept that email and app-specific password")
        if response.status_code != 207:
            raise FeedError(f"iCloud answered {response.status_code}")
        try:
            return url, ElementTree.fromstring(data)
        except ElementTree.ParseError:
            raise FeedError("iCloud sent an answer that could not be read") from None
    raise FeedError("iCloud redirected too many times")


def _find_address(account: Account, url: str, prop: str, tag: str) -> str:
    query = f'<d:propfind {XMLNS}><d:prop><{prop}/></d:prop></d:propfind>'
    final, answer = _ask(account, "PROPFIND", url, query, "0")
    href = answer.find(f".//{tag}/{DAV}href")
    if href is None or not href.text:
        raise FeedError("iCloud didn't say where the calendars are")
    return urljoin(final, href.text.strip())


def list_calendars(account: Account) -> list[dict]:
    principal = _find_address(
        account, START, "d:current-user-principal", f"{DAV}current-user-principal"
    )
    home = _find_address(account, principal, "c:calendar-home-set", f"{CAL}calendar-home-set")
    query = (
        f"<d:propfind {XMLNS}><d:prop><d:displayname/><d:resourcetype/>"
        "<a:calendar-color/><c:supported-calendar-component-set/></d:prop></d:propfind>"
    )
    final, answer = _ask(account, "PROPFIND", home, query, "1")
    found = []
    for item in answer.findall(f"{DAV}response"):
        if item.find(f".//{DAV}resourcetype/{CAL}calendar") is None:
            continue
        kinds = [c.get("name") for c in item.iter(f"{CAL}comp")]
        if kinds and "VEVENT" not in kinds:
            continue  # a Reminders list
        color = (item.findtext(f".//{APPLE}calendar-color") or "").strip()[:7]
        url = urljoin(final, item.findtext(f"{DAV}href", "").strip())
        found.append(
            {
                "id": calendar_id(url),
                "name": (item.findtext(f".//{DAV}displayname") or "").strip() or "iCloud calendar",
                "color": color.lower() if len(color) == 7 and color.startswith("#") else None,
                "url": url,
            }
        )
    return found


def fetch_events(calendar: Calendar) -> bytes:
    """Recent and upcoming events as one iCalendar file."""
    now = datetime.now(timezone.utc)
    # Reaches past the display, so the saved copy lasts through a long outage.
    begin, end = now - timedelta(days=14), now + timedelta(days=120)
    query = (
        f"<c:calendar-query {XMLNS}><d:prop><c:calendar-data/></d:prop>"
        '<c:filter><c:comp-filter name="VCALENDAR"><c:comp-filter name="VEVENT">'
        f'<c:time-range start="{begin:%Y%m%dT%H%M%SZ}" end="{end:%Y%m%dT%H%M%SZ}"/>'
        "</c:comp-filter></c:comp-filter></c:filter></c:calendar-query>"
    )
    _, answer = _ask(calendar.account, "REPORT", calendar.url, query, "1")
    combined = icalendar.Calendar()
    combined.add("prodid", "-//CalAgg//EN")
    combined.add("version", "2.0")
    zones = set()
    for data in answer.iter(f"{CAL}calendar-data"):
        try:
            part = icalendar.Calendar.from_ical(data.text or "")
        except ValueError:
            continue  # one unreadable event shouldn't hide the others
        for component in part.subcomponents:
            if component.name == "VTIMEZONE":
                if str(component.get("TZID")) in zones:
                    continue
                zones.add(str(component.get("TZID")))
            combined.add_component(component)
    return combined.to_ical()
