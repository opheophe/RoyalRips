"""Notifications API used by the bell and toasts."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from .auth import require_login
from . import events
from .state import get_state

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.get("")
async def list_notifications(
    request: Request,
    after: int = 0,
    limit: int = 50,
    user: str = Depends(require_login),
):
    state = get_state(request)
    events = state.notifications.list(after=after, limit=limit, newest=after <= 0)
    all_events = state.notifications.list(after=0, limit=200)
    return JSONResponse(
        {
            "ok": True,
            "events": events,
            "latest": max((int(e.get("id") or 0) for e in all_events), default=after),
        }
    )


@router.post("/clear")
async def clear_notifications(request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    state.notifications.clear()
    events.record(
        state,
        "info",
        "Notifications cleared",
        "",
        page="/",
        category="Web",
        details=["Cleared the notification history."],
        notify=False,
    )
    return JSONResponse({"ok": True})


@router.get("/{event_id}")
async def get_notification(
    event_id: int, request: Request, user: str = Depends(require_login)
):
    state = get_state(request)
    for event in state.notifications.list(after=0, limit=200):
        if int(event.get("id") or 0) == event_id:
            return JSONResponse({"ok": True, "event": event})
    raise HTTPException(status_code=404, detail="Notification not found")
