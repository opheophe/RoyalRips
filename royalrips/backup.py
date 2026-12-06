"""Backup creation and retention.

``create_backup`` is UI-agnostic: progress is reported through a callback and
cancellation through the ``state`` dict, so the GUI and headless entrypoints
can share it.
"""

import zipfile
from datetime import datetime
from pathlib import Path

from . import paths


def last_backup_date(backup_dir: Path | None = None) -> datetime | None:
    directory = Path(backup_dir) if backup_dir is not None else paths.BACKUP_DIR
    directory.mkdir(parents=True, exist_ok=True)
    backups = sorted(directory.glob("Backup *.zip"), key=lambda f: f.stat().st_mtime, reverse=True)
    return datetime.fromtimestamp(backups[0].stat().st_mtime) if backups else None


def create_backup(
    state: dict,
    *,
    settings_paths=(),
    books_dir: Path | None = None,
    backup_dir: Path | None = None,
    keep: int = 3,
    on_progress=None,
) -> Path | None:
    """Zip settings and books into ``backup_dir``, pruning older archives.

    ``state`` must contain ``cancel`` (bool). ``on_progress(index, total)`` is
    called after each file is written. Returns the archive path, or ``None``
    if cancelled.
    """
    books_root = Path(books_dir) if books_dir is not None else paths.BOOKS_DIR
    directory = Path(backup_dir) if backup_dir is not None else paths.BACKUP_DIR
    directory.mkdir(parents=True, exist_ok=True)

    zip_path = directory / f"Backup {datetime.now().strftime('%Y-%m-%d %H%M')}.zip"

    items = []
    for path in settings_paths:
        path = Path(path)
        if path.exists():
            items.append((path, path.name))
    if books_root.exists():
        for entry in sorted(books_root.rglob("*")):
            if entry.is_file():
                items.append((entry, str(entry.relative_to(books_root.parent))))

    total = len(items)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for index, (full_path, arc_name) in enumerate(items, 1):
            if state.get("cancel"):
                zf.close()
                zip_path.unlink(missing_ok=True)
                return None
            zf.write(full_path, arc_name)
            if on_progress is not None:
                on_progress(index, total)

    backups = sorted(directory.glob("Backup *.zip"), key=lambda f: f.stat().st_mtime, reverse=True)
    for old in backups[keep:]:
        old.unlink()
    return zip_path
