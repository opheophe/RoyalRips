"""Login dependency, client-IP handling and failed-login lockout."""

from __future__ import annotations

import time
from collections import defaultdict

from fastapi import HTTPException, Request

MAX_ATTEMPTS = 5
WINDOW_SECONDS = 15 * 60

_failures: dict[str, list[float]] = defaultdict(list)


def client_ip(request: Request) -> str:
    config = request.app.state.web_config
    if config.trust_proxy:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def is_locked(ip: str) -> bool:
    now = time.time()
    _failures[ip] = [t for t in _failures[ip] if now - t < WINDOW_SECONDS]
    return len(_failures[ip]) >= MAX_ATTEMPTS


def record_failure(ip: str) -> None:
    _failures[ip].append(time.time())


def clear_failures(ip: str) -> None:
    _failures.pop(ip, None)


async def require_login(request: Request) -> str:
    """Page requests redirect; API requests get a JSON 401."""
    config = request.app.state.web_config
    if config.needs_setup:
        if request.url.path.startswith("/api/"):
            raise HTTPException(status_code=401, detail="Setup required")
        raise HTTPException(status_code=307, headers={"Location": "/setup"})

    user = request.session.get("user")
    if user:
        return user

    if request.url.path.startswith("/api/"):
        raise HTTPException(status_code=401, detail="Not authenticated")
    raise HTTPException(status_code=307, headers={"Location": "/login"})
