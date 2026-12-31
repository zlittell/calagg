"""Reads and writes config.toml, keeping the person's own comments and layout."""

import hashlib
import os
import threading
import tomllib
from pathlib import Path

import tomlkit
from tomlkit.items import Table

from .config import Config, ConfigError, parse_config, parse_toml

GENERAL = ("timezone", "week_start", "weeks", "refresh_minutes", "host", "port")


class Conflict(Exception):
    """The file changed after the page loaded it."""


def _version(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16] if data else ""


class Settings:
    def __init__(self, path: Path):
        self.path = path.resolve()  # so that saving through a symlink keeps the link
        self.problem: str | None = None
        self.config = Config()
        self._lock = threading.RLock()
        self._seen: str | None = None
        self.reload()

    def _read(self) -> bytes:
        try:
            return self.path.read_bytes()
        except FileNotFoundError:
            return b""

    def _parse(self, data: bytes) -> Config:
        try:
            return parse_toml(data.decode())
        except UnicodeDecodeError as exc:
            raise ConfigError("config.toml is not plain UTF-8 text") from exc

    def reload(self) -> bool:
        """Pick up edits made to the file. True if there is a new valid config."""
        with self._lock:
            try:
                data = self._read()
            except OSError as exc:
                self.problem = f"config.toml can't be read ({type(exc).__name__})"
                return False
            if _version(data) == self._seen:
                return False
            self._seen = _version(data)
            try:
                self.config = self._parse(data)
            except ConfigError as exc:
                self.problem = str(exc)
                return False
            self.problem = None
            return True

    def describe(self) -> dict:
        """Everything the settings page needs. Links and passwords stay here."""
        with self._lock:
            self.reload()
            config = self.config
            return {
                "version": self._seen,
                "first_run": self._seen == "",
                "problem": self.problem,
                "timezone": config.timezone.key,
                "week_start": config.week_start,
                "weeks": config.weeks,
                "refresh_minutes": config.refresh_minutes,
                "host": config.host,
                "port": config.port,
                "home_url": config.home.url if config.home else None,
                "home_tiles": list(config.home_tiles),
                "home_names": config.home_names,
                "accounts": [{"id": a.id, "username": a.username} for a in config.accounts],
                "calendars": [
                    {
                        "id": c.id,
                        "name": c.name,
                        "color": c.color,
                        "account": c.account.id if c.account else None,
                    }
                    for c in config.calendars
                ],
            }

    def _edit(self, change, version: str | None = None) -> None:
        with self._lock:
            data = self._read()
            if version is not None and version != _version(data):
                raise Conflict
            current = self._parse(data)  # never build on top of a broken file
            document = tomlkit.parse(data.decode())
            change(document, current)
            text = tomlkit.dumps(document)
            parse_config(document.unwrap())
            if tomllib.loads(text) != document.unwrap():
                raise ConfigError("the settings could not be written safely; nothing was changed")
            self._write(text.encode())
            self.reload()

    def _write(self, data: bytes) -> None:
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.unlink(missing_ok=True)
        # Only this user may read it: it holds private links and passwords.
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(self.path)

    def save(self, payload: dict) -> None:
        wanted = payload.get("calendars")
        if not isinstance(wanted, list) or not all(isinstance(c, dict) for c in wanted):
            raise ConfigError("the calendar list is missing")

        def change(document, current: Config) -> None:
            for key in GENERAL:
                if key in payload and document.get(key) != payload[key]:
                    if not isinstance(payload[key], (str, int)):
                        raise ConfigError(f"{key} is not valid")
                    document[key] = payload[key]
            old = dict(zip((c.id for c in current.calendars), document.get("calendars", [])))
            tables = []
            for item in wanted:
                if "id" in item:
                    table = old.pop(item["id"], None) if isinstance(item["id"], str) else None
                    if table is None:
                        raise Conflict
                    keys = ("name", "color")
                else:
                    table, keys = tomlkit.table(), ("name", "color", "account", "url")
                if not isinstance(table, Table):  # written inline by hand
                    plain, table = table, tomlkit.table()
                    table.update(plain)
                for key in keys:
                    if item.get(key) is not None and table.get(key) != item[key]:
                        if not isinstance(item[key], str):
                            raise ConfigError(f"a calendar's {key} is not valid")
                        table[key] = item[key]
                tables.append(table)
            _replace_tables(document, "calendars", tables)
            tiles = payload.get("home_tiles")
            if current.home and tiles is not None and tiles != list(current.home_tiles):
                document["home_assistant"]["tiles"] = tiles
            names = payload.get("home_names")
            if current.home and isinstance(names, dict):
                kept = current.home_tiles if tiles is None else tiles
                names = {
                    k: v.strip() for k, v in names.items()
                    if k in kept and isinstance(v, str) and v.strip()
                }
                if names != current.home_names:
                    document["home_assistant"].pop("names", None)
                    if names:
                        document["home_assistant"]["names"] = names

        self._edit(change, payload.get("version", ""))

    def save_account(self, username: str, password: str) -> str:
        """Add an iCloud account, or update the password of a known one."""
        saved = {}

        def change(document, current: Config) -> None:
            for account, table in zip(current.accounts, document.get("accounts", [])):
                if account.username.lower() == username.lower():
                    table["password"] = password
                    saved["id"] = account.id
                    return
            known = {a.id for a in current.accounts}
            number = 1
            while (account_id := "icloud" if number == 1 else f"icloud-{number}") in known:
                number += 1
            table = tomlkit.table()
            table.update(
                {"id": account_id, "type": "icloud", "username": username, "password": password}
            )
            _replace_tables(document, "accounts", [*document.get("accounts", []), table])
            saved["id"] = account_id

        self._edit(change)
        return saved["id"]

    def remove_account(self, account_id: str) -> None:
        """Forget the password, along with the calendars that need it."""

        def change(document, _current: Config) -> None:
            for key, field in (("calendars", "account"), ("accounts", "id")):
                kept = [t for t in document.get(key, []) if t.get(field) != account_id]
                _replace_tables(document, key, kept)

        self._edit(change)

    def save_home(self, url: str, token: str) -> None:
        """The address and token are only saved together, so nobody can point a
        saved token at another address."""

        def change(document, _current: Config) -> None:
            if "home_assistant" not in document:
                document["home_assistant"] = tomlkit.table()
            document["home_assistant"].update({"url": url, "token": token})

        self._edit(change)

    def remove_home(self) -> None:
        self._edit(lambda document, _current: document.pop("home_assistant", None))


def _replace_tables(document, key: str, tables: list) -> None:
    if len(tables) == len(document.get(key, [])) and all(
        new is old for new, old in zip(tables, document.get(key, []))
    ):
        return  # edited in place, so the layout is untouched
    if not tables:
        document.pop(key, None)
        return
    array = tomlkit.aot()
    for table in tables:
        array.append(table)
    document[key] = array
