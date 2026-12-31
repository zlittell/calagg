import argparse
import logging
import os
import signal
import sys
import tempfile
import threading
from pathlib import Path

import waitress

from . import __version__
from .app import create_app
from .demo import DEMO_CONFIG
from .settings import Settings
from .store import Store

ROOT = Path(__file__).resolve().parents[2]
log = logging.getLogger("calagg")


def check_writable(folder: Path) -> None:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=folder):
            pass
    except OSError as exc:
        sys.exit(
            f"CalAgg can't write to {folder} ({exc.strerror}). "
            f"Its owner needs to be {os.getuid()}:{os.getgid()}."
        )


def serve(config_path: Path, cache_dir: Path | None) -> None:
    settings = Settings(config_path)
    if settings.problem:
        sys.exit(f"Config problem: {settings.problem}")
    config = settings.config
    store = Store(config, cache_dir)

    def check_settings() -> None:
        before = settings.problem
        if settings.reload():
            log.info("config.toml changed; using the new settings")
            store.reconfigure(settings.config)
        elif settings.problem and settings.problem != before:
            log.warning("ignoring config.toml until it is fixed: %s", settings.problem)

    threading.Thread(target=store.run_forever, args=(check_settings,), daemon=True).start()
    # In a container the address is decided outside, so config.toml has no say.
    host, port = os.environ.get("CALAGG_HOST"), os.environ.get("CALAGG_PORT")
    app = create_app(store, settings, ROOT / "frontend" / "dist", managed=bool(host or port))
    log.info("CalAgg %s", __version__)
    waitress.serve(app, host=host or config.host, port=int(port or config.port))


def main() -> None:
    parser = argparse.ArgumentParser(prog="calagg", description="Family calendar wall display")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--config", type=Path, help="use this config.toml")
    parser.add_argument("--demo", action="store_true", help="show made-up events")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    # Leave cleanly when stopped by systemd or kill, so temporary files go too.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    if args.demo:
        with tempfile.TemporaryDirectory(prefix="calagg-demo-") as folder:
            path = Path(folder) / "config.toml"
            path.write_text(DEMO_CONFIG)
            serve(path, cache_dir=None)
    else:
        data = Path(os.environ.get("CALAGG_DATA", ROOT))
        check_writable(data)
        serve(args.config or data / "config.toml", data / "cache")


if __name__ == "__main__":
    main()
