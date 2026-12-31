"""Home Assistant tiles: a chosen few devices, with the token kept on this side."""

import json
import threading
import time
from datetime import datetime, timezone, tzinfo

from .config import HomeAssistant
from .sources import FeedError, send

TOGGLES = {"light", "switch", "fan", "input_boolean"}
RUNS = {"scene", "script"}
# Shown but never controlled from the wall: locks, covers (garage doors), alarms.
STATUS_ONLY = {
    "lock", "cover", "alarm_control_panel", "binary_sensor", "sensor", "person",
    "weather", "media_player", "vacuum", "water_heater",
}
SUPPORTED = TOGGLES | RUNS | STATUS_ONLY | {"climate"}

_OPENINGS = {"door", "window", "garage_door", "opening"}
_DETECTORS = {"motion", "occupancy", "presence", "smoke", "gas", "carbon_monoxide", "sound", "vibration"}
_DANGERS = {"smoke", "gas", "carbon_monoxide", "moisture", "problem", "safety"}


def call(home: HomeAssistant, method: str, path: str, **options):
    response, body = send(
        method,
        home.url + path,
        headers={"Authorization": f"Bearer {home.token}"},
        allow_redirects=False,  # the token only ever goes to the address it was saved with
        **options,
    )
    if response.status_code in (401, 403):
        raise TokenRejected("Home Assistant didn't accept the access token")
    if response.status_code not in (200, 201):
        raise FeedError(f"Home Assistant answered {response.status_code}")
    try:
        return json.loads(body)
    except ValueError:
        raise FeedError("that address doesn't look like Home Assistant") from None


class TokenRejected(FeedError):
    pass


def check(home: HomeAssistant) -> None:
    answer = call(home, "GET", "/api/")
    if not isinstance(answer, dict) or "message" not in answer:
        raise FeedError("that address doesn't look like Home Assistant")


def _number(value) -> float | None:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _moment(state: str, zone: tzinfo) -> str:
    try:
        when = datetime.fromisoformat(state).astimezone(zone)
    except ValueError:
        return state
    clock = f"{when.hour % 12 or 12}:{when:%M %p}"
    if when.date() == datetime.now(zone).date():
        return clock
    return f"{when:%b} {when.day}, {clock}"


def _status(domain: str, state: str, info: dict, zone: tzinfo) -> tuple[str, bool]:
    """What the tile says, and whether it needs a second look."""
    words = state.replace("_", " ").capitalize()
    kind = info.get("device_class")
    if state in ("unavailable", "unknown") and domain not in RUNS:
        return "Not responding" if state == "unavailable" else "Unknown", False
    if domain == "light" and state == "on" and _number(info.get("brightness")):
        return f"On, {max(1, round(info['brightness'] / 2.55))}%", False
    if domain == "lock":
        return words, state != "locked"
    if domain == "cover":
        return words, state != "closed" and kind in ("garage", "door", "gate")
    if domain == "alarm_control_panel":
        return words, state in ("triggered", "pending")
    if domain == "binary_sensor":
        on = state == "on"
        alert = on and kind in _DANGERS
        if kind in _OPENINGS:
            return "Open" if on else "Closed", alert
        if kind in _DETECTORS:
            return "Detected" if on else "Clear", alert
        if kind == "moisture":
            return "Wet" if on else "Dry", alert
        if kind in ("problem", "safety"):
            return "Problem" if on else "OK", alert
        return words, alert
    if domain == "sensor" and kind == "timestamp":
        return _moment(state, zone), False
    if domain == "sensor":
        unit = info.get("unit_of_measurement") or ""
        return (f"{state}{'' if unit[:1] in ('°', '%') else ' '}{unit}" if unit else words), False
    if domain == "person":
        return {"home": "Home", "not_home": "Away"}.get(state, state), False
    if domain in ("weather", "climate"):
        now = _number(info.get("temperature" if domain == "weather" else "current_temperature"))
        return words + (f", {now:g}°" if now is not None else ""), False
    return words, False


def tile(entity: dict, zone: tzinfo = timezone.utc, name: str | None = None) -> dict:
    entity_id, state = entity["entity_id"], str(entity.get("state", "unknown"))
    info = entity.get("attributes") or {}
    domain = entity_id.split(".")[0]
    target = _number(info.get("temperature")) if domain == "climate" else None
    reachable = state != "unavailable"
    action = None
    if reachable and domain in TOGGLES:
        action = "toggle"
    elif reachable and domain in RUNS:
        action = "run"
    elif reachable and target is not None:
        action = "temperature"
    status, alert = _status(domain, state, info, zone)
    return {
        "id": entity_id,
        "name": name or str(info.get("friendly_name") or entity_id),
        "status": "" if domain in RUNS and reachable else status,
        "alert": alert,
        "on": domain in TOGGLES and state == "on",
        "action": action,
        "target": target,
    }


class Home:
    """Shares one download between every open page."""

    def __init__(self, get_config):
        self._get_config = get_config
        self._lock = threading.Lock()
        self._states: list[dict] = []
        self._fetched: tuple[HomeAssistant, float] | None = None
        self._rejected: HomeAssistant | None = None

    def _home(self) -> HomeAssistant:
        home = self._get_config().home
        if not home:
            raise FeedError("Home Assistant isn't connected")
        return home

    def _entities(self, home: HomeAssistant, fresh: bool = False) -> list[dict]:
        with self._lock:
            if self._rejected == home:
                # Home Assistant can ban an address that keeps sending a bad token.
                raise TokenRejected("Home Assistant didn't accept the access token")
            known = self._fetched
            if fresh or not known or known[0] != home or time.monotonic() - known[1] > 2:
                try:
                    states = call(home, "GET", "/api/states")
                except TokenRejected:
                    self._rejected = home
                    raise
                if not isinstance(states, list):
                    raise FeedError("Home Assistant sent an answer that could not be read")
                self._states = [s for s in states if isinstance(s, dict) and "entity_id" in s]
                self._fetched = (home, time.monotonic())
            return self._states

    def tiles(self, fresh: bool = False) -> list[dict]:
        home = self._home()
        entities = {e["entity_id"]: e for e in self._entities(home, fresh)}
        config, missing = self._get_config(), {"state": "unavailable"}
        return [
            tile(
                entities.get(entity_id, {"entity_id": entity_id, **missing}),
                config.timezone,
                config.home_names.get(entity_id),
            )
            for entity_id in config.home_tiles
        ]

    def choices(self) -> list[dict]:
        zone = self._get_config().timezone
        found = [
            {"id": t["id"], "name": t["name"], "status": t["status"]}
            for t in (tile(e, zone) for e in self._entities(self._home()))
            if t["id"].split(".")[0] in SUPPORTED
        ]
        return sorted(found, key=lambda t: t["name"].lower())

    def act(self, entity_id: str, request: dict) -> list[dict]:
        """Only what a tile offers, and only for devices chosen as tiles."""
        home = self._home()
        current = next((t for t in self.tiles() if t["id"] == entity_id), None)
        action = current and current["action"]
        if not action or request.get("action") != action:
            raise FeedError("that can't be controlled from here")
        domain, data = entity_id.split(".")[0], {"entity_id": entity_id}
        if action == "temperature":
            wanted = _number(request.get("value"))
            info = next(
                e.get("attributes") or {}
                for e in self._entities(home) if e["entity_id"] == entity_id
            )
            low, high = _number(info.get("min_temp")), _number(info.get("max_temp"))
            if wanted is None or low is None or high is None or not low <= wanted <= high:
                raise FeedError("that temperature is out of range")
            service, data["temperature"] = "set_temperature", wanted
        elif action == "toggle":
            # Say which way, so that a double tap or an old page can't do the opposite.
            if not isinstance(request.get("value"), bool):
                raise FeedError("that can't be controlled from here")
            service = "turn_on" if request["value"] else "turn_off"
        else:
            service = "turn_on"
        call(home, "POST", f"/api/services/{domain}/{service}", json=data)
        return self.tiles(fresh=True)
