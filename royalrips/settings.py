"""Application settings stored in ``Settings.ini``.

The file stays the single source of truth so an existing install keeps its
values and the format remains readable outside the app. Web-only options live
in a ``[Web]`` section; desktop geometry keys are preserved but ignored by the
web UI.
"""

import configparser
import os
import tempfile
from pathlib import Path

from . import paths

DEFAULTS = {
    "Window": {
        "width": "1500",
        "height": "560",
        "split": "500",
        "split_preview": "500",
        "preview_width": "1000",
        "preview_zoom": "0",
        "table_font_size": "9",
        "delay": "2000",
        "requests_per_minute": "0",
        "see_hidden": "true",
        "show_preview": "true",
    },
    "Backup": {
        "keep": "3",
    },
    "Web": {
        "rows_per_page": "100",
        "timezone": "Europe/Stockholm",
        "log_keep": "10",
        "notifications": "true",
    },
}


def load_settings(path: Path | None = None) -> configparser.ConfigParser:
    config = configparser.ConfigParser()
    config.read_dict(DEFAULTS)
    target = Path(path) if path is not None else paths.SETTINGS_FILE
    if target.exists():
        config.read(target, encoding="utf-8")
    return config


def save_settings(config: configparser.ConfigParser, path: Path | None = None) -> None:
    target = Path(path) if path is not None else paths.SETTINGS_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".Settings-", suffix=".ini", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            config.write(f)
        os.replace(tmp_name, target)
    finally:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass


def get_bool(config: configparser.ConfigParser, section: str, key: str, fallback: bool = False) -> bool:
    try:
        value = config.get(section, key, fallback="true" if fallback else "false")
    except (configparser.NoSectionError, configparser.NoOptionError):
        return fallback
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def get_int(config: configparser.ConfigParser, section: str, key: str, fallback: int = 0) -> int:
    try:
        return int(str(config.get(section, key, fallback=str(fallback))).strip())
    except (ValueError, configparser.NoSectionError, configparser.NoOptionError):
        return fallback


def as_dict(config: configparser.ConfigParser) -> dict:
    """Flat, JSON-friendly view used by the Settings page."""
    return {
        "delay": get_int(config, "Window", "delay", 2000),
        "requests_per_minute": get_int(config, "Window", "requests_per_minute", 0),
        "see_hidden": get_bool(config, "Window", "see_hidden", True),
        "show_preview": get_bool(config, "Window", "show_preview", True),
        "backup_keep": get_int(config, "Backup", "keep", 3),
        "rows_per_page": get_int(config, "Web", "rows_per_page", 100),
        "timezone": config.get("Web", "timezone", fallback="Europe/Stockholm"),
        "notifications": get_bool(config, "Web", "notifications", True),
    }


def apply_dict(config: configparser.ConfigParser, values: dict) -> None:
    """Write validated values back into the config object."""
    for section in ("Window", "Backup", "Web"):
        if not config.has_section(section):
            config.add_section(section)

    def put(section: str, key: str, value: str) -> None:
        config.set(section, key, value)

    if "delay" in values:
        put("Window", "delay", str(max(0, int(values["delay"]))))
    if "requests_per_minute" in values:
        put(
            "Window",
            "requests_per_minute",
            str(max(0, int(values["requests_per_minute"]))),
        )
    if "see_hidden" in values:
        put("Window", "see_hidden", "true" if values["see_hidden"] else "false")
    if "show_preview" in values:
        put("Window", "show_preview", "true" if values["show_preview"] else "false")
    if "backup_keep" in values:
        put("Backup", "keep", str(max(1, int(values["backup_keep"]))))
    if "rows_per_page" in values:
        put("Web", "rows_per_page", str(max(10, min(1000, int(values["rows_per_page"])))))
    if "timezone" in values:
        put("Web", "timezone", str(values["timezone"]).strip() or "Europe/Stockholm")
    if "notifications" in values:
        put("Web", "notifications", "true" if values["notifications"] else "false")
