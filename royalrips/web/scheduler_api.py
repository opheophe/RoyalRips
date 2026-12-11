"""Scheduler tab API."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from .auth import require_login
from .state import get_state

router = APIRouter(prefix="/api/schedules", tags=["scheduler"])


def _payload(request: Request) -> dict:
    state = get_state(request)
    return {
        "jobs": state.scheduler.list(),
        "operations": state.scheduler.operations(),
        "books": [
            {"id": b.id, "title": b.title, "author": b.author, "status": b.status}
            for b in state.books.all_books()
        ],
    }


@router.get("")
async def list_schedules(request: Request, user: str = Depends(require_login)):
    return JSONResponse({"ok": True, **_payload(request)})


@router.get("/operations")
async def operations(request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    return JSONResponse({"ok": True, "operations": state.scheduler.operations()})


@router.post("")
async def add_schedule(request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    payload = await request.json()
    try:
        definition = state.scheduler.add(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse({"ok": True, "schedule": definition, **_payload(request)}, status_code=201)


@router.put("/{job_id}")
async def update_schedule(job_id: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    payload = await request.json()
    try:
        definition = state.scheduler.update(job_id, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if definition is None:
        raise HTTPException(status_code=404, detail="Schedule not found")
    return JSONResponse({"ok": True, "schedule": definition, **_payload(request)})


@router.delete("/{job_id}")
async def delete_schedule(job_id: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    label = next(
        (str(item.get("label") or item.get("id") or job_id) for item in state.scheduler.list() if str(item.get("id")) == job_id),
        job_id,
    )
    if not state.scheduler.delete(job_id):
        raise HTTPException(status_code=404, detail="Schedule not found")
    event = state.notifications.publish(
        "success",
        "Schedule deleted",
        label,
        page="/scheduler",
        details=[f"Deleted schedule {label}."],
    )
    return JSONResponse({"ok": True, **_payload(request), "notification": event})


@router.post("/{job_id}/run")
async def run_schedule(job_id: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    if not state.scheduler.run_now(job_id):
        raise HTTPException(status_code=404, detail="Schedule not found")
    return JSONResponse({"ok": True})
