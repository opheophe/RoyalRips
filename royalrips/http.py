"""Browser-fingerprint HTTP client for Royal Road.

Royal Road sits behind Cloudflare, which serves a "Just a moment..." JavaScript
challenge to plain Python clients (urllib/httpx). ``curl_cffi`` impersonates a
real browser's TLS handshake, so fiction and chapter pages load normally. When
``curl_cffi`` is not installed we fall back to ``urllib`` so the app still runs,
accepting that Royal Road may then refuse the request.

Every request goes through a single :class:`RequestGate`. The gate is the one
place that enforces the configured delay, so chapter pages, book pages, cover
images and inline images are all paced the same way. Repeated 403/429 responses
add an exponential cooldown instead of hammering Royal Road.
"""

from __future__ import annotations

import random
import re
import threading
import time
from collections import deque
from contextlib import contextmanager
from urllib.request import Request, urlopen

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,"
    "image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.royalroad.com/",
}

_IMPERSONATE = "chrome120"

# One retry is enough for a transient Cloudflare 403; a hard block should not
# multiply the run time. The cooldown after a final block backs the next
# request off instead of immediately trying the next book.
_MAX_ATTEMPTS = 2
_RETRY_403_SECONDS = 15.0
_RETRY_429_SECONDS = 30.0
_COOLDOWN_BASE_SECONDS = 60.0
_COOLDOWN_MAX_SECONDS = 600.0
_COOLDOWN_MAX_STREAK = 8

try:
    from curl_cffi import requests as _curl_requests

    _HAS_CURL_CFFI = True
except Exception:  # pragma: no cover - depends on the environment
    _curl_requests = None
    _HAS_CURL_CFFI = False


class HttpError(Exception):
    """An HTTP error response (status is not 2xx)."""

    def __init__(self, status: int, url: str, *, detail: str = ""):
        message = f"HTTP {status} for {url}"
        if detail:
            message = f"{message} ({detail})"
        super().__init__(message)
        self.status = status
        self.url = url
        self.detail = detail


class RequestGate:
    """Serialise requests and keep them under the configured rate.

    ``interval`` is the minimum gap between the start of two requests. ``jitter``
    randomises that gap by ±``jitter`` (0.2 = ±20%). ``max_per_window`` caps how
    many requests may start inside a rolling 60 second window; ``0`` derives a
    budget from the interval with 20% headroom, and a negative value disables
    the window cap. A cooldown set after a 403/429 is honoured before the next
    request is allowed through.
    """

    def __init__(
        self,
        *,
        sleep=time.sleep,
        monotonic=time.monotonic,
        jitter: float = 0.2,
    ):
        self._sleep = sleep
        self._monotonic = monotonic
        self._wait_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._window = 60.0
        self._interval = 0.0
        self._jitter = max(0.0, min(1.0, float(jitter)))
        self._max_per_window = 0
        self._last: float | None = None
        self._history: deque[float] = deque()
        self._cooldown_until = 0.0

    def configure(
        self,
        *,
        interval: float | None = None,
        max_per_window: int | None = None,
        jitter: float | None = None,
    ) -> None:
        with self._state_lock:
            if interval is not None:
                self._interval = max(0.0, float(interval))
            if max_per_window is not None:
                self._max_per_window = int(max_per_window)
            if jitter is not None:
                self._jitter = max(0.0, min(1.0, float(jitter)))

    def cooldown(self, seconds: float) -> None:
        with self._state_lock:
            until = self._monotonic() + max(0.0, float(seconds))
            self._cooldown_until = max(self._cooldown_until, until)

    def reset(self) -> None:
        with self._state_lock:
            self._interval = 0.0
            self._jitter = 0.2
            self._max_per_window = 0
            self._last = None
            self._history.clear()
            self._cooldown_until = 0.0

    def _gap(self) -> float:
        with self._state_lock:
            interval = self._interval
            jitter = self._jitter
        if interval <= 0:
            return 0.0
        if jitter:
            interval *= 1 + random.uniform(-jitter, jitter)
        return max(0.0, interval)

    def _budget(self) -> int:
        # Caller holds ``_state_lock``.
        if self._max_per_window < 0:
            return 0
        if self._max_per_window > 0:
            return self._max_per_window
        if self._interval <= 0:
            return 0
        return max(1, int((self._window / self._interval) * 0.8))

    def _wait_for_turn(self) -> None:
        gap = self._gap()
        while True:
            with self._state_lock:
                now = self._monotonic()
                while self._history and now - self._history[0] >= self._window:
                    self._history.popleft()
                target = max(now, self._cooldown_until)
                if self._last is not None:
                    target = max(target, self._last + gap)
                budget = self._budget()
                if budget and len(self._history) >= budget:
                    target = max(target, self._history[0] + self._window)
            remaining = target - now
            if remaining <= 0:
                break
            self._sleep(remaining)
        with self._state_lock:
            now = self._monotonic()
            self._last = now
            self._history.append(now)

    @contextmanager
    def slot(self):
        """Hold the gate for one request, waiting until it is this call's turn."""
        self._wait_lock.acquire()
        try:
            self._wait_for_turn()
            yield
        finally:
            self._wait_lock.release()


_gate = RequestGate()


class _BlockStreak:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._count = 0

    def success(self) -> None:
        with self._lock:
            self._count = 0

    def failure(self) -> float:
        with self._lock:
            self._count = min(self._count + 1, _COOLDOWN_MAX_STREAK)
            count = self._count
        return min(_COOLDOWN_MAX_SECONDS, _COOLDOWN_BASE_SECONDS * (2 ** (count - 1)))

    def reset(self) -> None:
        with self._lock:
            self._count = 0


_streak = _BlockStreak()

_session = None
_session_lock = threading.Lock()

_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


def configure(
    delay_ms: int | None = None,
    *,
    max_per_minute: int | None = None,
    jitter: float | None = None,
) -> None:
    """Update the module-wide request pacing.

    ``delay_ms`` is the minimum gap between requests. ``max_per_minute`` of 0
    derives a budget from the delay (80% of the delay's rate), a negative value
    disables the rolling-window cap.
    """
    if delay_ms is not None:
        _gate.configure(interval=max(0, int(delay_ms)) / 1000.0)
    if max_per_minute is not None:
        _gate.configure(max_per_window=int(max_per_minute))
    if jitter is not None:
        _gate.configure(jitter=float(jitter))


def reset() -> None:
    """Clear pacing, cooldown and the shared session (used by tests)."""
    global _session
    _gate.reset()
    _streak.reset()
    with _session_lock:
        _session = None


def _get_session():
    global _session
    if _session is None:
        with _session_lock:
            if _session is None:
                session = _curl_requests.Session(impersonate=_IMPERSONATE)
                session.headers.update(_HEADERS)
                _session = session
    return _session


def _retry_after(response, default: float) -> float:
    value = (getattr(response, "headers", {}) or {}).get("Retry-After")
    if value:
        try:
            return max(1.0, float(str(value).strip()))
        except (TypeError, ValueError):
            pass
    return default


def _describe_block(response) -> str:
    """Summarise why Cloudflare refused a request (headers + page title)."""
    headers = getattr(response, "headers", {}) or {}
    parts: list[str] = []
    mitigated = headers.get("cf-mitigated") or headers.get("cf-mitigated-type")
    if mitigated:
        parts.append(f"cf-mitigated={mitigated}")
    ray = headers.get("cf-ray")
    if ray:
        parts.append(f"cf-ray={ray}")
    try:
        body = response.content or b""
    except Exception:
        body = b""
    if body:
        text = body[:20000].decode("utf-8", errors="replace")
        match = _TITLE_RE.search(text)
        if match:
            title = re.sub(r"\s+", " ", match.group(1)).strip()
            if title:
                parts.append(f"title={title[:120]!r}")
    return "; ".join(parts)


def get(url: str, *, timeout: float = 20.0) -> bytes:
    """Fetch ``url`` and return the response body.

    Requests are paced by the shared gate. A 403/429 is retried once after a
    short backoff; a final block puts a cooldown on the next request so the job
    does not keep hitting Royal Road while it is refusing traffic.

    Raises :class:`HttpError` for non-2xx status codes. Returns an empty byte
    string only for an empty 2xx response body.
    """
    if not _HAS_CURL_CFFI:
        request = Request(url, headers={"User-Agent": _USER_AGENT})
        with _gate.slot():
            with urlopen(request, timeout=timeout) as response:
                return response.read()

    session = _get_session()
    for attempt in range(_MAX_ATTEMPTS):
        with _gate.slot():
            response = session.get(url, headers=_HEADERS, timeout=timeout)
            status = response.status_code
            if status < 400:
                _streak.success()
                return response.content
            detail = _describe_block(response)
            if status in (403, 429) and attempt + 1 < _MAX_ATTEMPTS:
                delay = _retry_after(
                    response,
                    _RETRY_403_SECONDS if status == 403 else _RETRY_429_SECONDS,
                )
            else:
                if status in (403, 429):
                    _gate.cooldown(_streak.failure())
                raise HttpError(status, url, detail=detail)
        # Wait outside the gate; the next slot picks the cooldown up.
        _gate.cooldown(delay)
    raise HttpError(403, url)  # pragma: no cover - the loop always returns/raises
