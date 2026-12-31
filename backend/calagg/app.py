"""The web app: a small JSON API plus the built React page."""

import re
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, abort, jsonify, request

from . import __version__, icloud
from .config import Account, ConfigError, parse_config
from .home import Home, check
from .settings import Conflict, Settings
from .sources import FeedError
from .store import Store


def create_app(store: Store, settings: Settings, frontend: Path, managed: bool = False) -> Flask:
    app = Flask(__name__, static_folder=str(frontend), static_url_path="")
    app.config["MAX_CONTENT_LENGTH"] = 256 * 1024
    home = Home(lambda: settings.config)
    running = (settings.config.host, settings.config.port)

    @app.before_request
    def only_from_our_own_page():
        """Other websites open in the same browser must not change settings."""
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return
        origin = request.headers.get("Origin")
        if not request.is_json or (origin and urlsplit(origin).netloc != request.host):
            abort(403)

    @app.after_request
    def never_store(response):
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(ConfigError)
    @app.errorhandler(FeedError)
    def explain(error):
        return jsonify(error=str(error)), 400

    @app.errorhandler(Conflict)
    def conflict(_error):
        return jsonify(error="the settings file changed after this page loaded. Discard your changes to load the latest."), 409

    @app.errorhandler(OSError)
    def disk(error):
        return jsonify(error=f"config.toml could not be saved ({type(error).__name__})"), 500

    def described():
        config = settings.config
        return jsonify(
            **settings.describe(),
            app_version=__version__,
            managed=managed,
            restart_needed=not managed and (config.host, config.port) != running,
        )

    def body() -> dict:
        data = request.get_json()
        if not isinstance(data, dict):
            abort(400)
        return data

    @app.get("/api/health")
    def health():
        return jsonify(version=__version__)

    @app.get("/api/calendar")
    def calendar():
        return jsonify(**store.snapshot(), home=settings.config.home is not None)

    @app.get("/api/settings")
    def read_settings():
        if settings.reload():
            store.reconfigure(settings.config)
        return described()

    @app.put("/api/settings")
    def write_settings():
        settings.save(body())
        store.reconfigure(settings.config)
        return described()

    @app.post("/api/accounts")
    def sign_in():
        data = body()
        username, password = data.get("username"), data.get("password")
        if not isinstance(username, str) or not isinstance(password, str) or not username.strip():
            raise ConfigError("enter the Apple Account email and the app-specific password")
        username, password = username.strip(), password.strip()
        # Apple's app-specific passwords always look like this. Checking first
        # keeps someone's real Apple password from being sent or saved.
        if not re.fullmatch(r"[a-z]{4}(-?[a-z]{4}){3}", password):
            raise ConfigError(
                "that isn't an app-specific password, which looks like abcd-efgh-ijkl-mnop"
            )
        found = icloud.list_calendars(Account("new", username, password))
        account_id = settings.save_account(username, password)
        store.reconfigure(settings.config)
        return jsonify(account=account_id, calendars=found, version=settings.describe()["version"])

    def find_account(account_id: str) -> Account:
        for account in settings.config.accounts:
            if account.id == account_id:
                return account
        abort(404)

    @app.get("/api/accounts/<account_id>/calendars")
    def account_calendars(account_id):
        return jsonify(account=account_id, calendars=icloud.list_calendars(find_account(account_id)))

    @app.delete("/api/accounts/<account_id>")
    def sign_out(account_id):
        find_account(account_id)
        settings.remove_account(account_id)
        store.reconfigure(settings.config)
        return described()

    @app.post("/api/home/connection")
    def connect_home():
        data = body()
        # Checked before anything is sent or saved.
        wanted = parse_config({"home_assistant": {"url": data.get("url"), "token": data.get("token")}})
        check(wanted.home)
        settings.save_home(wanted.home.url, wanted.home.token)
        store.reconfigure(settings.config)
        return described()

    @app.delete("/api/home/connection")
    def disconnect_home():
        settings.remove_home()
        store.reconfigure(settings.config)
        return described()

    @app.get("/api/home/tiles")
    def home_tiles():
        return jsonify(tiles=home.tiles())

    @app.get("/api/home/choices")
    def home_choices():
        return jsonify(choices=home.choices())

    @app.post("/api/home/tiles/<entity_id>")
    def use_tile(entity_id):
        return jsonify(tiles=home.act(entity_id, body()))

    @app.get("/")
    def index():
        if not (frontend / "index.html").exists():
            return "The page is not built yet. Run: cd frontend && npm run build", 503
        return app.send_static_file("index.html")

    return app
