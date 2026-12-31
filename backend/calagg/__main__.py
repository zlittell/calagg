import argparse
import logging
import signal
import sys
import tempfile
import threading
from pathlib import Path

import waitress

from .app import create_app
from .demo import DEMO_CONFIG
from .settings import Settings
from .store import Store

ROOT = Path(__file__).resolve().parents[2]
log = logging.getLogger("calagg")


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
    app = create_app(store, settings, ROOT / "frontend" / "dist")
    waitress.serve(app, host=config.host, port=config.port)


def main() -> None:
    parser = argparse.ArgumentParser(prog="calagg", description="Family calendar wall display")
    parser.add_argument("--config", type=Path, default=ROOT / "config.toml")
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
        serve(args.config, ROOT / "cache")


if __name__ == "__main__":
    main()
