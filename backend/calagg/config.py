"""The shape of config.toml, and the checks on it."""

import hashlib
import ipaddress
import re
import tomllib
from dataclasses import dataclass, field
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

# Given out in order to calendars that have no color of their own.
PALETTE = (
    "#2f6fb0", "#b4483a", "#3d7a4e", "#8a5a9e", "#b36b00",
    "#167d86", "#b03a75", "#5b6470", "#6b6a1f", "#4a4fb5",
)


class ConfigError(Exception):
    """A mistake in the settings, worded for the person who made it."""


@dataclass(frozen=True)
class Account:
    id: str
    username: str
    password: str = field(repr=False)


@dataclass(frozen=True)
class Calendar:
    id: str  # derived from the link, so it survives renames and reordering
    name: str
    color: str
    url: str = field(repr=False)  # secret: keep it out of logs and tracebacks
    account: Account | None = None


@dataclass(frozen=True)
class HomeAssistant:
    url: str
    token: str = field(repr=False)


@dataclass(frozen=True)
class Config:
    timezone: ZoneInfo = ZoneInfo("UTC")
    calendars: tuple[Calendar, ...] = ()
    accounts: tuple[Account, ...] = ()
    week_start: str = "sunday"
    weeks: int = 4
    refresh_minutes: int = 10
    host: str = "127.0.0.1"
    port: int = 8000
    home: HomeAssistant | None = None
    home_tiles: tuple[str, ...] = ()
    home_names: dict[str, str] = field(default_factory=dict)


def calendar_id(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:16]


def is_icloud(url: str) -> bool:
    """Apple passwords may only ever be sent to these addresses."""
    parts = urlsplit(url)
    return (
        parts.scheme == "https"
        and (parts.hostname or "").endswith(".icloud.com")
        and parts.port in (None, 443)
    )


def _integer(raw: dict, key: str, default: int, low: int, high: int) -> int:
    value = raw.get(key, default)
    if type(value) is not int or not low <= value <= high:
        raise ConfigError(f"{key} must be a whole number from {low} to {high}")
    return value


def _text(raw: dict, key: str, owner: str, default: str | None = None) -> str:
    value = raw.get(key, default)
    if not isinstance(value, str) or not value.strip() or len(value) > 4000:
        raise ConfigError(f"{owner} needs a {key}")
    return value.strip()


def _tables(raw: dict, key: str) -> list[dict]:
    value = raw.get(key, [])
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise ConfigError(f"{key} must be written as [[{key}]] blocks")
    return value


def _home(raw: dict) -> tuple[HomeAssistant | None, tuple[str, ...], dict[str, str]]:
    item = raw.get("home_assistant")
    if item is None:
        return None, (), {}
    owner = "home_assistant"
    if not isinstance(item, dict):
        raise ConfigError("home_assistant must be written as a [home_assistant] block")
    url, token = _text(item, "url", owner).rstrip("/"), _text(item, "token", owner)
    if not re.fullmatch(r"https?://[^/\s?#@]+", url):
        raise ConfigError("the Home Assistant address should look like http://192.168.1.50:8123")
    if not re.fullmatch(r"[\x21-\x7e]+", token):
        raise ConfigError("the Home Assistant token has spaces or odd characters in it")
    tiles = item.get("tiles", [])
    if not isinstance(tiles, list) or not all(
        isinstance(t, str) and re.fullmatch(r"[a-z0-9_]+\.[a-z0-9_]+", t) for t in tiles
    ):
        raise ConfigError('home_assistant tiles should look like ["light.kitchen", "lock.front_door"]')
    names = item.get("names", {})
    if not isinstance(names, dict) or not all(
        isinstance(n, str) and n.strip() and len(n) <= 80 for n in names.values()
    ):
        raise ConfigError('home_assistant names should look like "cover.garage" = "Garage door"')
    return HomeAssistant(url, token), tuple(dict.fromkeys(tiles)), dict(names)


def parse_config(raw: dict) -> Config:
    try:
        timezone = ZoneInfo(raw.get("timezone", "UTC"))
    except (KeyError, ValueError, TypeError, OSError) as exc:
        raise ConfigError("timezone must be a name like America/New_York") from exc

    week_start = raw.get("week_start", "sunday")
    if week_start not in ("sunday", "monday"):
        raise ConfigError("week_start must be sunday or monday")

    accounts: dict[str, Account] = {}
    for number, item in enumerate(_tables(raw, "accounts"), start=1):
        owner = f"account {number}"
        account_id = _text(item, "id", owner)
        if item.get("type") != "icloud":
            raise ConfigError(f'{owner} needs type = "icloud"')
        if account_id in accounts:
            raise ConfigError(f"two accounts have the id {account_id!r}")
        accounts[account_id] = Account(
            account_id, _text(item, "username", owner), _text(item, "password", owner)
        )

    items = _tables(raw, "calendars")
    taken = {str(item.get("color")).lower() for item in items}
    spare = [color for color in PALETTE if color not in taken]
    calendars: dict[str, Calendar] = {}
    for number, item in enumerate(items, start=1):
        name = _text(item, "name", f"calendar {number}")
        url = re.sub(r"^webcals?://", "https://", _text(item, "url", f"calendar {name!r}"))
        if not url.startswith(("https://", "http://", "demo:")):
            raise ConfigError(f"calendar {name!r} needs an https:// or webcal:// link")
        account = None
        if "account" in item:
            account = accounts.get(item["account"]) if isinstance(item["account"], str) else None
            if not account:
                raise ConfigError(f"calendar {name!r} uses an account that isn't in the file")
            if not is_icloud(url):
                raise ConfigError(f"calendar {name!r} has a link that isn't on icloud.com")
        color = item.get("color")
        if color is None:
            color = spare.pop(0) if spare else PALETTE[number % len(PALETTE)]
        if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            raise ConfigError(f"calendar {name!r} needs a color like #2f6fb0")
        key = calendar_id(url)
        if key in calendars:
            raise ConfigError(f"{calendars[key].name!r} and {name!r} are the same calendar")
        calendars[key] = Calendar(key, name, color.lower(), url, account)

    home, home_tiles, home_names = _home(raw)
    host = _text(raw, "host", "the config", "127.0.0.1")
    try:
        ipaddress.ip_address(host)
    except ValueError as exc:
        raise ConfigError("host must be 127.0.0.1, 0.0.0.0 or this machine's own IP address") from exc

    return Config(
        timezone=timezone,
        calendars=tuple(calendars.values()),
        accounts=tuple(accounts.values()),
        week_start=week_start,
        weeks=_integer(raw, "weeks", 4, 1, 6),
        refresh_minutes=_integer(raw, "refresh_minutes", 10, 1, 1440),
        host=host,
        port=_integer(raw, "port", 8000, 1, 65535),
        home=home,
        home_tiles=home_tiles,
        home_names=home_names,
    )


def parse_toml(text: str) -> Config:
    try:
        return parse_config(tomllib.loads(text))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"config.toml has a typing mistake: {exc}") from exc
