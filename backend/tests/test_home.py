import json
from zoneinfo import ZoneInfo

import pytest

from calagg import home as home_module
from calagg.config import ConfigError, parse_config
from calagg.home import tile
from test_settings import HAND_WRITTEN, Harness

TOKEN = "secret-token-123"
URL = "http://192.168.1.50:8123"
LOGIN = {"url": URL + "/", "token": TOKEN}


@pytest.fixture
def house(monkeypatch):
    """A stand-in for Home Assistant."""
    calls = []
    states = {
        "light.kitchen": ("on", {"friendly_name": "Kitchen light", "brightness": 128}),
        "light.porch": ("off", {}),
        "lock.front": ("unlocked", {"friendly_name": "Front door"}),
        "cover.garage": ("open", {"device_class": "garage"}),
        "climate.hall": ("heat", {"current_temperature": 68, "temperature": 70, "min_temp": 45, "max_temp": 90}),
        "scene.movie": ("2026-01-01T00:00:00", {"friendly_name": "Movie night"}),
        "automation.hidden": ("on", {}),
    }

    class Response:
        def __init__(self, status):
            self.status_code = status

    def send(method, url, headers, allow_redirects, **options):
        assert allow_redirects is False
        calls.append((method, url, options.get("json")))
        if headers != {"Authorization": f"Bearer {TOKEN}"}:
            return Response(401), b"401: Unauthorized"
        if url == URL + "/api/":
            return Response(200), b'{"message": "API running."}'
        if url == URL + "/api/states":
            listed = [{"entity_id": k, "state": s, "attributes": a} for k, (s, a) in states.items()]
            return Response(200), json.dumps(listed).encode()
        entity = options["json"]["entity_id"]
        if url.endswith(("/turn_on", "/turn_off")):
            states[entity] = (url.rsplit("_", 1)[1], states[entity][1])
        return Response(200), b"[]"

    monkeypatch.setattr(home_module, "send", send)
    return calls


def connected(tmp_path, *tiles):
    h = Harness(tmp_path, HAND_WRITTEN)
    assert h.http.post("/api/home/connection", json=LOGIN).status_code == 200
    assert h.put(home_tiles=list(tiles)).status_code == 200
    return h


def test_connect_choose_and_disconnect(tmp_path, house):
    h = connected(tmp_path, "light.kitchen", "lock.front")
    assert h.saved()["home_assistant"] == {"url": URL, "token": TOKEN, "tiles": ["light.kitchen", "lock.front"]}
    assert "# my notes" in h.path.read_text()
    assert h.http.get("/api/calendar").json["home"] is True
    choices = [c["id"] for c in h.http.get("/api/home/choices").json["choices"]]
    assert "light.porch" in choices and "automation.hidden" not in choices
    for path in ("/api/settings", "/api/calendar", "/api/home/tiles", "/api/home/choices"):
        assert TOKEN not in h.http.get(path).text
    h.http.delete("/api/home/connection", json={})
    assert TOKEN not in h.path.read_text()
    assert h.http.get("/api/calendar").json["home"] is False


def test_tiles_can_be_switched(tmp_path, house):
    h = connected(tmp_path, "light.kitchen", "scene.movie")
    answer = h.http.post("/api/home/tiles/light.kitchen", json={"action": "toggle", "value": False})
    assert answer.json["tiles"][0]["status"] == "Off"
    assert ("POST", URL + "/api/services/light/turn_off", {"entity_id": "light.kitchen"}) in house
    assert h.http.post("/api/home/tiles/scene.movie", json={"action": "run"}).status_code == 200


def test_only_safe_actions_on_chosen_devices(tmp_path, house):
    h = connected(tmp_path, "lock.front", "cover.garage", "climate.hall", "light.kitchen")
    for entity, request in {
        "lock.front": {"action": "toggle", "value": False},
        "cover.garage": {"action": "run"},
        "light.porch": {"action": "toggle", "value": True},  # not one of the tiles
        "light.kitchen": {"action": "toggle"},
        "climate.hall": {"action": "temperature", "value": 200},
    }.items():
        assert h.http.post(f"/api/home/tiles/{entity}", json=request).status_code == 400
    assert not [c for c in house if c[0] == "POST"]
    good = {"action": "temperature", "value": 71}
    assert h.http.post("/api/home/tiles/climate.hall", json=good).status_code == 200
    assert house[-2][2] == {"entity_id": "climate.hall", "temperature": 71}


def test_a_bad_token_is_not_saved_or_repeated(tmp_path, house):
    h = Harness(tmp_path, HAND_WRITTEN)
    answer = h.http.post("/api/home/connection", json={"url": URL, "token": "wrong"})
    assert "didn't accept" in answer.json["error"]
    assert h.path.read_text() == HAND_WRITTEN

    h.path.write_text(HAND_WRITTEN + f'\n[home_assistant]\nurl = "{URL}"\ntoken = "cancelled"\n')
    h.settings.reload()
    before = len(house)
    for _ in range(3):
        assert h.http.get("/api/home/tiles").status_code == 400
    assert len(house) == before + 1


def test_the_address_cannot_change_without_the_token(tmp_path, house):
    h = connected(tmp_path, "light.kitchen")
    assert h.http.post("/api/home/connection", json={"url": "http://evil.example"}).status_code == 400
    h.put(home_url="http://evil.example")
    assert h.saved()["home_assistant"]["url"] == URL


def test_what_tiles_say():
    def shown(entity_id, state, **info):
        t = tile({"entity_id": entity_id, "state": state, "attributes": info})
        return t["status"], t["alert"], t["action"]

    assert shown("light.a", "on", brightness=128) == ("On, 50%", False, "toggle")
    assert shown("light.a", "unavailable") == ("Not responding", False, None)
    assert shown("lock.a", "unlocked") == ("Unlocked", True, None)
    assert shown("cover.a", "open", device_class="garage") == ("Open", True, None)
    assert shown("binary_sensor.a", "on", device_class="moisture") == ("Wet", True, None)
    assert shown("binary_sensor.a", "off", device_class="door") == ("Closed", False, None)
    assert shown("sensor.a", "71.5", unit_of_measurement="°F") == ("71.5°F", False, None)
    assert shown("climate.a", "heat", current_temperature=68, temperature=70) == ("Heat, 68°", False, "temperature")
    assert shown("climate.a", "heat_cool", temperature=None)[2] is None


def test_tiles_can_be_renamed(tmp_path, house):
    h = connected(tmp_path, "cover.garage", "lock.front")
    names = {"cover.garage": " Garage door ", "lock.front": "", "light.porch": "Not a tile"}
    assert h.put(home_names=names).status_code == 200
    assert h.saved()["home_assistant"]["names"] == {"cover.garage": "Garage door"}
    shown = [t["name"] for t in h.http.get("/api/home/tiles").json["tiles"]]
    assert shown == ["Garage door", "Front door"]
    assert h.put(home_tiles=["lock.front"]).status_code == 200
    assert "names" not in h.saved()["home_assistant"]


def test_times_are_readable():
    zone = ZoneInfo("America/Chicago")
    entity = {"entity_id": "sensor.a", "state": "2020-01-02T20:56:04+00:00",
              "attributes": {"device_class": "timestamp"}}
    assert tile(entity, zone)["status"] == "Jan 2, 2:56 PM"


def test_config_mistakes():
    for bad in ({"url": "192.168.1.50", "token": "x"}, {"url": URL}, {"url": URL, "token": "x", "tiles": ["kitchen"]}):
        with pytest.raises(ConfigError):
            parse_config({"home_assistant": bad})
