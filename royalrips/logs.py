"""Logging helpers: per-area daily logs plus crash reports.

Existing installs have ``Operations``/``Errors`` files; they are still listed
under the Books and Errors groups so no history disappears. New writes go to
the area that produced them (Books, Scheduler, Backup, Web) and to Errors for
failures.
"""

import sys
import traceback
from datetime import datetime
from pathlib import Path

from . import paths

CATEGORIES = ("Books", "Scheduler", "Backup", "Web", "Events", "Errors")
CRASH_GROUP = "Crash"
_MAX_READ = 4 * 1024 * 1024


def _write_crash(exc_type, exc_value, exc_tb) -> None:
    paths.LOGS_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    log_path = paths.LOGS_DIR / f"crash_{now.strftime('%Y-%m-%d %H%M%S')}.txt"
    try:
        with open(log_path, "w", encoding="utf-8") as f:
            traceback.print_exception(exc_type, exc_value, exc_tb, file=f)
    except Exception:
        pass
    old = sorted(paths.LOGS_DIR.glob("crash_*.txt"), key=lambda p: p.stat().st_mtime, reverse=True)
    for p in old[paths.LOG_KEEP:]:
        try:
            p.unlink()
        except Exception:
            pass


def _exception_logger(exc_type, exc_value, exc_tb):
    _write_crash(exc_type, exc_value, exc_tb)
    sys.__excepthook__(exc_type, exc_value, exc_tb)


def install_excepthook() -> None:
    sys.excepthook = _exception_logger


def log_operation(msg: str, category: str = "Books") -> None:
    _append(category, msg)


def log_error(msg: str, *, ts: float | None = None) -> None:
    _append("Errors", msg, ts=ts)


def log_web(msg: str) -> None:
    _append("Web", msg)


def log_scheduler(msg: str) -> None:
    _append("Scheduler", msg)


def log_backup(msg: str) -> None:
    _append("Backup", msg)


def _append(kind: str, msg: str, *, ts: float | None = None) -> None:
    try:
        paths.LOGS_DIR.mkdir(parents=True, exist_ok=True)
        now = datetime.fromtimestamp(ts) if ts is not None else datetime.now()
        log_path = paths.LOGS_DIR / f"{kind} {now.strftime('%Y-%m-%d')}.log"
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"{now.strftime('%H:%M:%S')} - {msg}\n")
        _prune(kind)
    except Exception:
        pass


def _prune(kind: str) -> None:
    old = sorted(
        paths.LOGS_DIR.glob(f"{kind} *.log"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for p in old[paths.LOG_KEEP:]:
        try:
            p.unlink()
        except Exception:
            pass


def _groups() -> dict[str, list[str]]:
    return {
        "Books": ["Books *.log", "Operations *.log"],
        "Scheduler": ["Scheduler *.log"],
        "Backup": ["Backup *.log"],
        "Web": ["Web *.log"],
        "Events": ["Events *.log"],
        "Errors": ["Errors *.log"],
        CRASH_GROUP: ["crash_*.txt"],
    }


def list_logs() -> dict[str, list[dict]]:
    """Return ``{group: [{name, size, modified}]}`` with newest first."""
    paths.LOGS_DIR.mkdir(parents=True, exist_ok=True)
    result: dict[str, list[dict]] = {}
    seen: set[str] = set()
    for group, patterns in _groups().items():
        files: list[Path] = []
        for pattern in patterns:
            for path in paths.LOGS_DIR.glob(pattern):
                if path.is_file() and path.name not in seen:
                    files.append(path)
                    seen.add(path.name)
        files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        if files:
            result[group] = [
                {
                    "name": p.name,
                    "size": p.stat().st_size,
                    "modified": datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds"),
                }
                for p in files
            ]
    return result


def log_file(name: str) -> Path | None:
    name = str(name or "").strip()
    if not name or Path(name).name != name:
        return None
    path = paths.LOGS_DIR / name
    return path if path.is_file() else None


def read_log(name: str) -> str | None:
    path = log_file(name)
    if path is None:
        return None
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            data = f.read(_MAX_READ)
        if path.stat().st_size > _MAX_READ:
            data += "\n… log truncated (download the file for the rest) …\n"
        return data
    except OSError:
        return None


def delete_log(name: str) -> bool:
    path = log_file(name)
    if path is None:
        return False
    try:
        path.unlink()
        return True
    except OSError:
        return False
