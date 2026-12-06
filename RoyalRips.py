"""Entry point for the RoyalRips web app.

The implementation lives in :mod:`royalrips.web.run`; this file stays the
stable script name used by ``run.bat`` and the Docker launch notes.
"""

from royalrips.web.run import main

if __name__ == "__main__":
    raise SystemExit(main())
