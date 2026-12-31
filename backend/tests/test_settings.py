import stat
import tomllib

import pytest
from flask.testing import FlaskClient

from calagg import icloud
from calagg.app import create_app
from calagg.config import PALETTE, Account, Calendar, ConfigError, calendar_id, parse_config
from calagg.settings import Settings
from calagg.sources import FeedError
from calagg.store import Store, parse

LINK = "https://calendar.google.com/calendar/ical/private-token/basic.ics"
APP_PASSWORD = "abcd-efgh-ijkl-mnop"
HAND_WRITTEN = f"""\
# my notes
timezone = "America/New_York"  # home

# the main one
[[calendars]]
name = "Mine"
url = "{LINK}"
"""


class Harness:
    def __init__(self, folder, text=None):
        self.path = folder / "config.toml"
        if text is not None:
            self.path.write_text(text)
        self.settings = Settings(self.path)
        self.store = Store(self.settings.config, folder / "cache", lambda _: b"")
        self.http: FlaskClient = create_app(self.store, self.settings, folder).test_client()

    def saved(self):
        return tomllib.loads(self.path.read_text())

    def put(self, **changes):
        now = self.http.get("/api/settings").json
        return self.http.put("/api/settings", json={
            "version": now["version"], "calendars": now["calendars"],
            "home_names": now["home_names"], **changes})


def test_first_run_starts_empty_and_creates_a_private_file(tmp_path):
    h = Harness(tmp_path)
    assert h.http.get("/api/settings").json["first_run"] is True
    answer = h.put(timezone="America/Chicago", weeks=3, calendars=[
        {"name": "Mine", "color": "#112233", "url": LINK}])
    assert answer.status_code == 200, answer.json
    assert h.saved()["calendars"] == [{"name": "Mine", "color": "#112233", "url": LINK}]
    assert stat.S_IMODE(h.path.stat().st_mode) == 0o600
    assert h.http.get("/api/calendar").json["timezone"] == "America/Chicago"


def test_links_and_passwords_are_never_sent_to_the_browser(tmp_path):
    h = Harness(tmp_path, HAND_WRITTEN + f"""
[[accounts]]
id = "icloud"
type = "icloud"
username = "a@example.com"
password = "{APP_PASSWORD}"
""")
    for path in ("/api/settings", "/api/calendar"):
        text = h.http.get(path).text
        assert "private-token" not in text and APP_PASSWORD not in text


def test_saving_keeps_comments_order_and_untouched_links(tmp_path):
    h = Harness(tmp_path, HAND_WRITTEN)
    mine = h.http.get("/api/settings").json["calendars"][0]
    answer = h.put(weeks=2, calendars=[
        {"name": "New", "color": "#445566", "url": "https://example.com/a.ics"},
        {**mine, "name": "Renamed", "color": "#abcdef"}])
    assert answer.status_code == 200, answer.json
    saved = h.saved()
    assert saved["weeks"] == 2
    assert [c["name"] for c in saved["calendars"]] == ["New", "Renamed"]
    assert saved["calendars"][1]["url"] == LINK
    assert "# my notes" in h.path.read_text() and "# home" in h.path.read_text()
    assert h.put(calendars=[]).status_code == 200
    assert "calendars" not in h.saved()


def test_a_bad_value_changes_nothing(tmp_path):
    h = Harness(tmp_path, HAND_WRITTEN)
    for bad in ({"weeks": 99}, {"timezone": "Mars/Base"}, {"host": "everyone"}, {"weeks": True},
                {"calendars": [{"name": "x", "url": "ftp://a"}]}):
        assert h.put(**bad).status_code == 400
        assert h.path.read_text() == HAND_WRITTEN


def test_edits_to_the_file_are_noticed_and_not_overwritten(tmp_path):
    h = Harness(tmp_path, HAND_WRITTEN)
    old = h.http.get("/api/settings").json
    h.path.write_text(HAND_WRITTEN.replace("Mine", "By hand"))
    stale = h.http.put("/api/settings", json={"version": old["version"], "calendars": []})
    assert stale.status_code == 409
    assert h.http.get("/api/settings").json["calendars"][0]["name"] == "By hand"
    assert h.http.get("/api/calendar").json["calendars"][0]["name"] == "By hand"

    h.path.write_text("weeks = = 2")
    broken = h.http.get("/api/settings").json
    assert "typing mistake" in broken["problem"]
    assert broken["calendars"][0]["name"] == "By hand"  # still running on the last good one
    assert h.put(weeks=3).status_code == 400
    assert h.path.read_text() == "weeks = = 2"


def test_other_websites_cannot_change_settings(tmp_path):
    h = Harness(tmp_path, HAND_WRITTEN)
    assert h.http.put("/api/settings", data="{}", content_type="text/plain").status_code == 403
    evil = {"Origin": "https://evil.example"}
    assert h.http.put("/api/settings", json={}, headers=evil).status_code == 403
    assert h.http.delete("/api/accounts/x").status_code == 403


def test_calendars_without_a_color_get_different_ones():
    items = [{"name": str(n), "url": f"https://example.com/{n}"} for n in range(4)]
    items[1]["color"] = PALETTE[0]
    colors = [c.color for c in parse_config({"calendars": items}).calendars]
    assert len(set(colors)) == 4


def test_removing_a_calendar_deletes_its_saved_copy(tmp_path):
    h = Harness(tmp_path, HAND_WRITTEN)
    copy = h.store._cache_path(h.settings.config.calendars[0])
    copy.write_text("private events")
    assert h.put(calendars=[]).status_code == 200
    assert not copy.exists()


# --- iCloud, against a stand-in for Apple's server ---

HOME = "https://p34-caldav.icloud.com:443/123/calendars/"


def dav(inner):
    return f'<multistatus xmlns="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">{inner}</multistatus>'


def entry(href, prop):
    return (f"<response><href>{href}</href><propstat><prop>{prop}</prop>"
            "<status>HTTP/1.1 200 OK</status></propstat></response>")


def ics(uid):
    return (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:x\r\nBEGIN:VTIMEZONE\r\nTZID:America/New_York\r\n"
        "BEGIN:STANDARD\r\nDTSTART:20071104T020000\r\nTZOFFSETFROM:-0400\r\nTZOFFSETTO:-0500\r\n"
        "END:STANDARD\r\nEND:VTIMEZONE\r\nBEGIN:VEVENT\r\n"
        f"UID:{uid}\r\nSUMMARY:{uid}\r\nDTSTART;TZID=America/New_York:20260601T090000\r\n"
        "END:VEVENT\r\nEND:VCALENDAR\r\n")


@pytest.fixture
def apple(monkeypatch):
    calls = []
    calendar, comps = "<collection/><C:calendar/>", "<C:supported-calendar-component-set>"
    pages = {
        ("PROPFIND", "https://caldav.icloud.com/"): dav(entry("/", (
            "<current-user-principal><href>/123/principal/</href></current-user-principal>"))),
        ("PROPFIND", "https://caldav.icloud.com/123/principal/"): dav(entry("/123/principal/", (
            f"<C:calendar-home-set><href>{HOME}</href></C:calendar-home-set>"))),
        ("PROPFIND", HOME): dav(
            entry("/123/calendars/", "<resourcetype><collection/></resourcetype>")
            + entry("/123/calendars/home/", (
                f"<displayname>Home</displayname><resourcetype>{calendar}</resourcetype>"
                '<calendar-color xmlns="http://apple.com/ns/ical/">#FF2D55FF</calendar-color>'
                f'{comps}<C:comp name="VEVENT"/></C:supported-calendar-component-set>'))
            + entry("/123/calendars/tasks/", (
                f"<displayname>Reminders</displayname><resourcetype>{calendar}</resourcetype>"
                f'{comps}<C:comp name="VTODO"/></C:supported-calendar-component-set>'))),
        ("REPORT", HOME + "home/"): dav("".join(
            entry(f"/{u}.ics", f"<C:calendar-data>{ics(u)}</C:calendar-data>") for u in "ab")),
    }

    class Response:
        def __init__(self, status):
            self.status_code, self.headers = status, {}

    def send(method, url, **options):
        calls.append((method, url))
        if options["auth"] != (b"a@example.com", APP_PASSWORD.encode()):
            return Response(401), b""
        return Response(207), pages[method, url].encode()

    monkeypatch.setattr(icloud, "send", send)
    return calls


def test_icloud_sign_in_add_and_sign_out(tmp_path, apple):
    h = Harness(tmp_path, HAND_WRITTEN)
    login = {"username": "a@example.com", "password": APP_PASSWORD}
    answer = h.http.post("/api/accounts", json=login).json
    [home] = answer["calendars"]  # Reminders are left out
    assert home.pop("id") == calendar_id(home["url"])
    assert home == {"name": "Home", "color": "#ff2d55", "url": HOME + "home/"}
    assert h.put(calendars=[{**home, "account": answer["account"]}]).status_code == 200
    assert h.settings.config.calendars[0].account.password == APP_PASSWORD

    h.http.post("/api/accounts", json=login)  # signing in again doesn't duplicate it
    assert len(h.saved()["accounts"]) == 1

    h.http.delete("/api/accounts/icloud", json={})
    assert APP_PASSWORD not in h.path.read_text() and "calendars" not in h.saved()


def test_icloud_events_are_combined_into_one_calendar(apple):
    account = Account("icloud", "a@example.com", APP_PASSWORD)
    data = icloud.fetch_events(Calendar("x", "Home", "#000000", HOME + "home/", account))
    names = [c.name for c in parse(data).subcomponents]
    assert sorted(names) == ["VEVENT", "VEVENT", "VTIMEZONE"]


def test_wrong_and_ordinary_passwords_are_not_saved(tmp_path, apple):
    h = Harness(tmp_path, HAND_WRITTEN)
    wrong = {"username": "a@example.com", "password": "aaaa-bbbb-cccc-dddd"}
    assert "didn't accept" in h.http.post("/api/accounts", json=wrong).json["error"]
    calls = len(apple)
    ordinary = {"username": "a@example.com", "password": "Hunter2!"}
    assert h.http.post("/api/accounts", json=ordinary).status_code == 400
    assert len(apple) == calls  # never left this machine
    assert h.path.read_text() == HAND_WRITTEN


def test_apple_password_only_goes_to_icloud(apple):
    account = Account("icloud", "a@example.com", APP_PASSWORD)
    for url in ("https://evil.example/", "http://p1.icloud.com/", "https://icloud.com.evil.example/"):
        with pytest.raises(FeedError):
            icloud.fetch_events(Calendar("x", "Home", "#000000", url, account))
    assert apple == []
    with pytest.raises(ConfigError):
        parse_config({
            "accounts": [{"id": "i", "type": "icloud", "username": "a", "password": "b"}],
            "calendars": [{"name": "x", "url": "https://evil.example/", "account": "i"}]})


def test_fifty_icloud_accounts_stay_separate(tmp_path, monkeypatch):
    def password(n):
        return "-".join([chr(97 + n // 26) * 4, chr(97 + n % 26) * 4, "aaaa", "aaaa"])

    people = {f"person{n}@example.com": (n, password(n)) for n in range(50)}
    revoked = set()

    class Response:
        headers = {}

        def __init__(self, status):
            self.status_code = status

    def send(method, url, **options):
        name, given = (part.decode() for part in options["auth"])
        n, right = people[name]
        home = f"https://p{n}-caldav.icloud.com/{n}/calendars/"
        if given != right or name in revoked:
            return Response(401), b""
        if url == icloud.START:
            page = entry("/", f"<current-user-principal><href>/{n}/</href></current-user-principal>")
        elif url == f"{icloud.START}{n}/":
            page = entry("/", f"<C:calendar-home-set><href>{home}</href></C:calendar-home-set>")
        elif url == home:  # everyone's calendar has the same name
            page = entry(f"/{n}/calendars/home/", (
                "<displayname>Home</displayname><resourcetype><C:calendar/></resourcetype>"))
        elif url == home + "home/":
            page = entry("/e.ics", f"<C:calendar-data>{ics(f'event{n}')}</C:calendar-data>")
        else:  # someone else's address
            return Response(403), b""
        return Response(207), dav(page).encode()

    monkeypatch.setattr(icloud, "send", send)
    h = Harness(tmp_path)
    for name, (_, secret) in people.items():
        login = {"username": name, "password": secret}
        answer = h.http.post("/api/accounts", json=login).json
        now = h.http.get("/api/settings").json["calendars"]
        added = [{**c, "account": answer["account"]} for c in answer["calendars"]]
        for item in added:
            del item["id"]
        assert h.put(calendars=now + added).status_code == 200

    revoked.add("person7@example.com")
    store = Store(Settings(h.path).config, None)  # as after a restart, with real downloads
    store.refresh()
    assert len(store._parsed) == 49
    assert [c["error"] is not None for c in store.snapshot()["calendars"]].index(True) == 7

    h.http.delete("/api/accounts/icloud-2", json={})
    assert len(h.saved()["accounts"]) == len(h.saved()["calendars"]) == 49
    again = {"username": "person1@example.com", "password": password(1)}
    assert h.http.post("/api/accounts", json=again).json["account"] == "icloud-2"


def test_a_container_decides_its_own_address(tmp_path):
    settings = Settings(tmp_path / "config.toml")
    http = create_app(Store(settings.config, None), settings, tmp_path, managed=True).test_client()
    answer = http.get("/api/settings").json
    assert answer["managed"] is True and answer["restart_needed"] is False
    assert http.get("/api/health").json["version"] == answer["app_version"]
