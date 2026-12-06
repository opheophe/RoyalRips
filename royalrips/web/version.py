"""Running version and build time.

The image build writes ``royalrips/web/VERSION``; a source checkout without
that file reports ``dev``.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

VERSION_FILE = Path(__file__).with_name("VERSION")


def current_version() -> str:
    try:
        value = VERSION_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return "dev"
    return value or "dev"


def current_build_time() -> str:
    try:
        stamp = VERSION_FILE.stat().st_mtime
    except OSError:
        return ""
    return datetime.fromtimestamp(stamp, tz=timezone.utc).isoformat(timespec="seconds")
