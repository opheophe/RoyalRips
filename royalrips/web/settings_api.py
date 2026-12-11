"""Settings tab API: application options, password and backups."""

from __future__ import annotations

import asyncio
import io
import shutil
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from .. import http, logs
from ..backup import create_backup, last_backup_date
from ..settings import apply_dict, as_dict, get_int, load_settings, save_settings
from . import events
from .auth import require_login
from .state import get_state

router = APIRouter(prefix="/api/settings", tags=["settings"])


def _disk_usage(folder: Path) -> int:
    if not folder.exists():
        return 0
    total = 0
    for path in folder.rglob("*"):
        try:
            if path.is_file():
                total += path.stat().st_size
        except OSError:
            pass
    return total


def _backups(config) -> list[dict]:
    directory = config.backup_dir
    if not directory.exists():
        return []
    files = sorted(directory.glob("Backup *.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
    return [
        {
            "name": p.name,
            "size": p.stat().st_size,
            "modified": p.stat().st_mtime,
        }
        for p in files
    ]


@router.get("")
async def get_settings(request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    settings = load_settings(state.config.settings_file)
    books = state.books.all_books()
    chapter_total = 0
    for book in books:
        chapter_total += len(state.chapters.get_chapters(book.id))
    last = last_backup_date(state.config.backup_dir)
    return JSONResponse(
        {
            "ok": True,
            "settings": as_dict(settings),
            "data_dir": str(state.config.data_dir),
            "books_dir": str(state.config.books_dir),
            "books": len(books),
            "chapters": chapter_total,
            "disk_usage": _disk_usage(state.config.books_dir),
            "web": {
                "username": state.config.username,
                "timezone": state.config.timezone,
                "cookie_secure": state.config.cookie_secure,
                "trust_proxy": state.config.trust_proxy,
            },
            "backups": _backups(state.config),
            "last_backup": last.isoformat(timespec="seconds") if last else "",
        }
    )


@router.put("")
async def update_settings(request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    payload = await request.json()
    settings = load_settings(state.config.settings_file)
    current = as_dict(settings)
    current.update(payload)
    try:
        apply_dict(settings, current)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    save_settings(settings, state.config.settings_file)

    saved = as_dict(settings)
    http.configure(
        saved["delay"],
        max_per_minute=saved["requests_per_minute"],
    )

    if payload.get("timezone"):
        state.config.set_timezone(str(payload["timezone"]))
        state.scheduler.set_timezone(state.config.timezone)
    events.record(
        state,
        "success",
        "Settings saved",
        "",
        page="/settings",
        category="Web",
        details=[
            "Updated " + ", ".join(sorted(payload)) + "." if payload else "No settings changed.",
        ],
        notify=False,
    )
    return JSONResponse({"ok": True, "settings": as_dict(settings)})


@router.post("/password")
async def change_password(request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    payload = await request.json()
    current = str(payload.get("current") or "")
    new = str(payload.get("new") or "")
    confirm = str(payload.get("confirm") or "")
    if len(new) < 8:
        raise HTTPException(status_code=400, detail="The new password must be at least 8 characters")
    if new != confirm:
        raise HTTPException(status_code=400, detail="The new passwords do not match")
    if not state.config.change_password(current, new):
        raise HTTPException(status_code=400, detail="The current password is incorrect")
    logs.log_web(f"Password changed for {state.config.username}")
    return JSONResponse({"ok": True})


@router.post("/username")
async def change_username(request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    payload = await request.json()
    current = str(payload.get("password") or "")
    username = str(payload.get("username") or "").strip()
    if not username:
        raise HTTPException(status_code=400, detail="A username is required")
    if not state.config.check_credentials(state.config.username, current):
        raise HTTPException(status_code=400, detail="The password is incorrect")
    state.config.username = username
    state.config.save()
    request.session["user"] = username
    events.record(
        state,
        "success",
        "Username changed",
        username,
        page="/settings",
        category="Web",
        details=[f"The web login username was changed to {username}."],
        notify=False,
    )
    return JSONResponse({"ok": True, "username": username})


@router.post("/backup")
async def create_backup_now(request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    settings = load_settings(state.config.settings_file)
    keep = get_int(settings, "Backup", "keep", 3)
    path = await asyncio.to_thread(
        create_backup,
        {"cancel": False},
        settings_paths=[
            state.config.settings_file,
            state.config.config_file,
            state.config.data_dir / "schedules.json",
        ],
        books_dir=state.config.books_dir,
        backup_dir=state.config.backup_dir,
        keep=keep,
    )
    if path is None:
        raise HTTPException(status_code=500, detail="Backup failed")
    event = events.record(
        state,
        "success",
        "Backup created",
        path.name,
        page="/settings",
        category="Backup",
        details=[
            f"Created backup {path.name}.",
            f"Kept the newest {keep} backup(s).",
        ],
    )
    return JSONResponse(
        {
            "ok": True,
            "name": Path(path).name,
            "backups": _backups(state.config),
            "notification": event,
        }
    )


@router.delete("/backup/{name}")
async def delete_backup(name: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    if Path(name).name != name or not name.endswith(".zip"):
        raise HTTPException(status_code=400, detail="Invalid backup name")
    path = state.config.backup_dir / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Backup not found")
    size = path.stat().st_size
    path.unlink()
    event = events.record(
        state,
        "success",
        "Backup deleted",
        name,
        page="/settings",
        category="Backup",
        details=[f"Deleted backup {name} ({size} bytes)."],
    )
    return JSONResponse(
        {"ok": True, "backups": _backups(state.config), "notification": event}
    )


@router.get("/backup/{name}/download")
async def download_backup(name: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    if Path(name).name != name or not name.endswith(".zip"):
        raise HTTPException(status_code=400, detail="Invalid backup name")
    path = state.config.backup_dir / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Backup not found")
    return FileResponse(path, media_type="application/zip", filename=name)


_ALLOWED_IMPORT = ("Settings.ini", "web.json", "schedules.json")


def _safe_arcname(name: str) -> str:
    """Normalise a zip entry name and reject path traversal."""
    name = (name or "").replace("\\", "/").lstrip("/")
    if not name:
        raise HTTPException(status_code=400, detail="Invalid entry in backup")
    parts = name.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise HTTPException(status_code=400, detail="Invalid entry in backup")
    return name


@router.post("/import")
async def import_backup(
    request: Request,
    user: str = Depends(require_login),
    file: UploadFile = File(...),
):
    state = get_state(request)
    filename = Path(file.filename or "").name
    if not filename.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="Choose a .zip backup file")

    raw = await file.read()
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        raise HTTPException(status_code=400, detail="That file is not a valid zip archive")

    data_dir = state.config.data_dir
    extracted = 0
    with archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            arcname = _safe_arcname(info.filename)
            if not (arcname.startswith("books/") or arcname in _ALLOWED_IMPORT):
                continue
            target = data_dir / arcname
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
            extracted += 1

    if extracted == 0:
        raise HTTPException(status_code=400, detail="No RoyalRips data was found in that archive")

    # Apply the imported configuration and schedules to the running process.
    state.config._load()
    settings = load_settings(state.config.settings_file)
    http.configure(
        get_int(settings, "Window", "delay", 2000),
        max_per_minute=get_int(settings, "Window", "requests_per_minute", 0),
    )
    state.scheduler.reload()
    try:
        state.scheduler.set_timezone(state.config.timezone)
    except Exception:
        pass

    event = events.record(
        state,
        "success",
        "Backup imported",
        f"{filename} restored {extracted} files.",
        page="/settings",
        category="Backup",
        details=[
            f"Imported {filename} and restored {extracted} file(s).",
            "Settings, schedules and the library were reloaded.",
        ],
    )
    return JSONResponse(
        {"ok": True, "name": filename, "imported": extracted, "notification": event}
    )
