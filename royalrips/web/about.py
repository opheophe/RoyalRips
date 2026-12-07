"""About page: build info, project links and update availability."""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import time

import httpx
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from .auth import require_login
from .changelog import latest_releases
from .version import current_build_time, current_version

router = APIRouter(prefix="/api/about", tags=["about"])

GITHUB_REPO = "opheophe/RoyalRips"
GITHUB_URL = f"https://github.com/{GITHUB_REPO}"
RELEASES_URL = f"{GITHUB_URL}/releases"
_RELEASES_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"

_latest_cache: dict = {"ts": 0.0, "data": None}
_CACHE_TTL = 3600.0


def _is_semver(value: str) -> bool:
    return bool(re.fullmatch(r"v?\d+\.\d+\.\d+", (value or "").strip()))


def _parse_version(value: str) -> tuple[int, ...]:
    parts: list[int] = []
    for part in value.split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def _newer(latest: str, current: str) -> bool:
    if not _is_semver(latest) or not _is_semver(current):
        return False
    return _parse_version(latest) > _parse_version(current)


_token_cache: dict = {"ts": 0.0, "value": ""}
_TOKEN_TTL = 3600.0


def _github_token() -> str:
    """Return a GitHub token from the environment or the gh CLI.

    A private repository hides its releases from unauthenticated requests, so
    the update check needs a token. Falling back to ``gh auth token`` lets a
    local install reuse the already-authenticated GitHub CLI.
    """
    token = os.environ.get("ROYALRIPS_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        return token.strip()
    if time.time() - float(_token_cache["ts"]) <= _TOKEN_TTL:
        return _token_cache["value"]
    value = ""
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        result = subprocess.run(
            ["gh", "auth", "token"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=flags,
        )
        if result.returncode == 0:
            value = (result.stdout or "").strip()
    except Exception:
        value = ""
    _token_cache["value"] = value
    _token_cache["ts"] = time.time()
    return value


def _github_headers() -> dict:
    headers = {"Accept": "application/vnd.github+json"}
    token = _github_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


async def check_for_updates() -> dict:
    """Fetch the latest release now and update the cache."""
    error = ""
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            resp = await client.get(_RELEASES_API, headers=_github_headers())
            if resp.status_code == 404:
                # No published release yet, or a private repository the
                # unauthenticated request cannot see. Treat it as "no release"
                # instead of an error.
                _latest_cache["data"] = None
            else:
                resp.raise_for_status()
                _latest_cache["data"] = resp.json()
    except Exception as exc:
        error = str(exc)
    _latest_cache["ts"] = time.time()
    summary = _summary()
    if error:
        summary["error"] = error
    return summary


def _summary() -> dict:
    data = _latest_cache.get("data") or {}
    latest = str(data.get("tag_name") or "").lstrip("vV")
    current = current_version()
    return {
        "ok": bool(data),
        "latest": latest,
        "current": current,
        "update_available": _newer(latest, current),
        "published": data.get("published_at") or "",
        "url": data.get("html_url") or RELEASES_URL,
        "name": data.get("name") or (f"v{latest}" if latest else ""),
        "body": data.get("body") or "",
    }


async def _latest_summary() -> dict:
    """Return the cached summary, refreshing it when empty or stale.

    The very first load after a restart has no cached release, so it fetches
    inline to show an answer immediately. A stale (but populated) cache is
    returned right away while a background task refreshes it.
    """
    age = time.time() - float(_latest_cache["ts"])
    has_data = bool(_latest_cache.get("data"))
    if has_data and age <= _CACHE_TTL:
        return _summary()
    if not has_data:
        return await check_for_updates()
    asyncio.get_running_loop().create_task(check_for_updates())
    return _summary()


@router.get("")
async def about(user: str = Depends(require_login)):
    summary = await _latest_summary()
    return JSONResponse(
        {
            "ok": True,
            "current": current_version(),
            "build_time": current_build_time(),
            "repo": GITHUB_URL,
            "releases": RELEASES_URL,
            "latest": summary,
            "changelog": latest_releases(),
        }
    )


@router.post("/check")
async def check(user: str = Depends(require_login)):
    summary = await check_for_updates()
    return JSONResponse({"ok": True, "latest": summary, "changelog": latest_releases()})
