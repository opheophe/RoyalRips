"""Logs tab API: list, read and download the files under the data folder."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, JSONResponse

from .. import logs
from .auth import require_login

router = APIRouter(prefix="/api/logs", tags=["logs"])


@router.get("")
async def list_logs(user: str = Depends(require_login)):
    return JSONResponse({"ok": True, "groups": logs.list_logs()})


@router.get("/{name}")
async def read_log(name: str, user: str = Depends(require_login)):
    content = logs.read_log(name)
    if content is None:
        raise HTTPException(status_code=404, detail="Log not found")
    return JSONResponse({"ok": True, "name": name, "content": content})


@router.get("/{name}/download")
async def download_log(name: str, user: str = Depends(require_login)):
    path = logs.log_file(name)
    if path is None:
        raise HTTPException(status_code=404, detail="Log not found")
    return FileResponse(path, filename=path.name, media_type="text/plain")


@router.delete("/{name}")
async def delete_log(name: str, user: str = Depends(require_login)):
    if not logs.delete_log(name):
        raise HTTPException(status_code=404, detail="Log not found")
    return JSONResponse({"ok": True})
