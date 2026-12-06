"""Command-line launcher for the RoyalRips web app.

The library paths are resolved from ``ROYALRIPS_DATA_DIR`` at import time, so
``--data-dir`` is applied to the environment before the web package is
imported.
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import webbrowser

DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8098


def _open_browser(url: str) -> None:
    def open_later() -> None:
        try:
            webbrowser.open(url)
        except Exception:
            pass

    threading.Timer(1.5, open_later).start()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the RoyalRips web app")
    parser.add_argument("--host", default=os.environ.get("ROYALRIPS_HOST", DEFAULT_HOST))
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("ROYALRIPS_PORT", str(DEFAULT_PORT))),
    )
    parser.add_argument("--data-dir", default=os.environ.get("ROYALRIPS_DATA_DIR", ""))
    parser.add_argument("--no-browser", action="store_true", help="Do not open a browser window")
    parser.add_argument("--browser", action="store_true", help="Open a browser window")
    parser.add_argument("--log-level", default=os.environ.get("ROYALRIPS_LOG_LEVEL", "info"))
    args = parser.parse_args(argv)

    if args.data_dir:
        os.environ["ROYALRIPS_DATA_DIR"] = args.data_dir
        # paths.DATA_DIR is computed on first import; make sure that import
        # happens after the environment is set.
        sys.modules.pop("royalrips.paths", None)

    import uvicorn

    from .main import create_app

    app = create_app()
    host = args.host
    port = args.port
    display_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    url = f"http://{display_host}:{port}/"

    wants_browser = args.browser or (
        not args.no_browser
        and os.environ.get("ROYALRIPS_NO_BROWSER", "").lower() not in ("1", "true", "yes")
        and sys.platform == "win32"
    )
    if wants_browser:
        _open_browser(url)

    print(f"RoyalRips listening on {url}")
    uvicorn.run(app, host=host, port=port, log_level=args.log_level)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
