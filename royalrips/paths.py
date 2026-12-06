"""Filesystem locations used by RoyalRips.

Code and bundled resources live in the program directory. Library data lives in
``ROYALRIPS_DATA_DIR`` when set (``/data`` in the container) and in the program
directory otherwise, so a local Windows install keeps its existing layout.

The library folder is resolved case-insensitively: older installs used
``Books`` while the current code writes ``books``. Linux containers treat those
as different names, so we use whichever folder already exists instead of
silently creating an empty second library.
"""

import os
import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys._MEIPASS)
    PROGRAM_DIR = Path(os.path.dirname(sys.executable))
else:
    BASE_DIR = Path(__file__).parent.parent
    PROGRAM_DIR = BASE_DIR

RESOURCES_DIR = BASE_DIR / "resources"
SCRIPTS_DIR = BASE_DIR / "scripts"


def _data_dir() -> Path:
    value = os.environ.get("ROYALRIPS_DATA_DIR", "").strip()
    if not value:
        return PROGRAM_DIR
    return Path(value).expanduser().resolve()


DATA_DIR = _data_dir()


def resolve_dir(parent: Path, name: str) -> Path:
    """Return ``parent/name``, matching an existing folder case-insensitively.

    Prefers the canonical spelling. When only a differently-cased folder
    exists (``Books`` on a case-sensitive filesystem) that folder is returned
    so data is never split across two directories.
    """
    canonical = parent / name
    if canonical.exists():
        return canonical
    try:
        for child in parent.iterdir():
            if child.is_dir() and child.name.casefold() == name.casefold():
                return child
    except OSError:
        pass
    return canonical


SETTINGS_FILE = DATA_DIR / "Settings.ini"
LOGS_DIR = DATA_DIR / "logs"
LOG_KEEP = 10
BACKUP_DIR = resolve_dir(DATA_DIR, "Backups")

BOOKS_DIR = resolve_dir(DATA_DIR, "books")
BOOKS_FILE = BOOKS_DIR / "books.xml"

WEB_CONFIG_FILE = DATA_DIR / "web.json"
SCHEDULES_FILE = DATA_DIR / "schedules.json"
NOTIFICATIONS_FILE = DATA_DIR / "notifications.json"

VERSION_FILE = Path(__file__).resolve().parent / "web" / "VERSION"


def resource(name: str) -> Path:
    return RESOURCES_DIR / name


def ensure_data_dir() -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR
