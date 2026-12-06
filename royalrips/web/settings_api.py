"""Settings tab API: application options, password and backups."""

from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from .. import logs
from ..backup import create_backup, last_backup_date
from ..settings import apply_dict, as_dict, get_int, load_settings, save_settings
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

    if payload.get("timezone"):
        state.config.set_timezone(str(payload["timezone"]))
        state.scheduler.set_timezone(state.config.timezone)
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
    return JSONResponse({"ok": True, "username": username})


@router.post("/backup")
async def create_backup_now(request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    settings = load_settings(state.config.settings_file)
    keep = get_int(settings, "Backup", "keep", 3)
    path = await asyncio.to_thread(
        create_backup,
        {"cancel": False},
        settings_paths=[state.config.settings_file],
        books_dir=state.config.books_dir,
        backup_dir=state.config.backup_dir,
        keep=keep,
    )
    if path is None:
        raise HTTPException(status_code=500, detail="Backup failed")
    logs.log_backup(f"Manual backup {path.name}")
    state.notifications.publish("success", "Backup created", path.name, page="/settings")
    return JSONResponse({"ok": True, "name": Path(path).name, "backups": _backups(state.config)})


@router.delete("/backup/{name}")
async def delete_backup(name: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    if Path(name).name != name or not name.endswith(".zip"):
        raise HTTPException(status_code=400, detail="Invalid backup name")
    path = state.config.backup_dir / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Backup not found")
    path.unlink()
    return JSONResponse({"ok": True, "backups": _backups(state.config)})
