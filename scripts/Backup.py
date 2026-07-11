import argparse
import zipfile
import os
import sys
import re
from pathlib import Path
from datetime import datetime


def create_backup(books_dir, settings_path, editor_settings_path, dest, keep):
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)

    now = datetime.now()
    zip_name = f"Backup {now.strftime('%Y-%m-%d %H%M')}.zip"
    zip_path = dest / zip_name

    items = []
    for path in [settings_path, editor_settings_path]:
        p = Path(path)
        if p.exists():
            items.append((p, p.name))

    books = Path(books_dir)
    if books.exists():
        for entry in sorted(books.rglob("*")):
            if entry.is_file():
                items.append((entry, str(entry.relative_to(books.parent))))

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for full_path, arc_name in items:
            zf.write(full_path, arc_name)

    backups = sorted(dest.glob("Backup *.zip"), key=lambda f: f.stat().st_mtime, reverse=True)
    for old in backups[keep:]:
        old.unlink()

    return zip_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="RoyalRips Backup")
    parser.add_argument("--books-dir", required=True)
    parser.add_argument("--settings", required=True)
    parser.add_argument("--editor-settings", required=True)
    parser.add_argument("--dest", required=True)
    parser.add_argument("--keep", type=int, default=3)
    args = parser.parse_args()

    result = create_backup(args.books_dir, args.settings, args.editor_settings, args.dest, args.keep)
    print(f"Backup saved: {result}")
