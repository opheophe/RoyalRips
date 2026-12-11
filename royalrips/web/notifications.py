"""Durable in-app task notifications.

Long-running actions publish a small result event. The browser polls the API,
shows new events as toasts and keeps the history in the bell panel. The store is
bounded and persisted so a result survives a page reload or restart.
"""

from __future__ import annotations

import json
import os
import secrets
import threading
import time
from pathlib import Path

MAX_EVENTS = 200
MAX_AGE_SECONDS = 14 * 24 * 60 * 60
MAX_MESSAGE_CHARS = 4000
MAX_DETAIL_LINES = 200
# A double-submitted action can finish twice with the same result. Suppress an
# identical event that arrives moments after the first one.
DEDUPE_SECONDS = 15.0
KINDS = {"success", "error", "warning", "info"}

# Display severity. A notification can be stored with a "success" kind while one
# of its detail lines is an error; the most severe line always wins.
SEVERITY_RANK = {"info": 0, "success": 1, "warning": 2, "error": 3}
SEVERITY_NAMES = ("info", "success", "warning", "error")
_ERROR_LEVELS = {"ERROR", "CRITICAL", "FATAL", "EXCEPTION"}
_WARNING_LEVELS = {"WARN", "WARNING"}


def severity_of(kind: str, details: list | None = None) -> str:
    """Return the display severity for an event and its detail lines."""
    rank = SEVERITY_RANK.get(kind, 0)
    for item in details or []:
        if not isinstance(item, dict):
            continue
        level = str(item.get("level") or "").strip().upper()
        if level in _ERROR_LEVELS:
            rank = max(rank, 3)
        elif level in _WARNING_LEVELS:
            rank = max(rank, 2)
    return SEVERITY_NAMES[rank]


def _clean(value: object, limit: int) -> str:
    text = str(value or "").strip()
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return text


class NotificationStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._events: list[dict] = []
        self._next_id = 1
        self._loaded = False

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        events = data.get("events")
        if isinstance(events, list):
            self._events = [e for e in events if isinstance(e, dict)]
        try:
            self._next_id = int(data.get("next_id") or 1)
        except (TypeError, ValueError):
            self._next_id = 1
        if self._events:
            self._next_id = max(self._next_id, max(int(e.get("id") or 0) for e in self._events) + 1)

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f".{self.path.name}.{secrets.token_hex(4)}.tmp")
        payload = {"next_id": self._next_id, "events": self._events}
        try:
            tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(tmp, self.path)
        finally:
            tmp.unlink(missing_ok=True)

    def _prune(self) -> None:
        cutoff = time.time() - MAX_AGE_SECONDS
        self._events = [e for e in self._events if float(e.get("ts") or 0) >= cutoff]
        self._events = self._events[-MAX_EVENTS:]

    def publish(
        self,
        kind: str,
        title: str,
        message: str = "",
        *,
        page: str = "",
        details: list[dict] | None = None,
    ) -> dict:
        with self._lock:
            self._load()
            clean_kind = kind if kind in KINDS else "info"
            clean_title = _clean(title, 200)
            clean_message = _clean(message, MAX_MESSAGE_CHARS)
            now = time.time()
            for old in reversed(self._events[-20:]):
                if (
                    now - float(old.get("ts") or 0) <= DEDUPE_SECONDS
                    and old.get("kind") == clean_kind
                    and old.get("title") == clean_title
                    and old.get("message") == clean_message
                ):
                    old["severity"] = severity_of(old.get("kind"), old.get("details"))
                    return old
            event = {
                "id": self._next_id,
                "kind": clean_kind,
                "title": clean_title,
                "message": clean_message,
                "page": _clean(page, 500),
                "ts": now,
                "details": [],
            }
            self._next_id += 1
            for item in details or []:
                if not isinstance(item, dict):
                    continue
                text = _clean(item.get("message"), MAX_MESSAGE_CHARS)
                if not text:
                    continue
                try:
                    line_ts = float(item.get("ts"))
                except (TypeError, ValueError):
                    line_ts = now
                event["details"].append(
                    {
                        "level": _clean(item.get("level"), 10).upper() or "INFO",
                        "message": text,
                        "ts": line_ts,
                    }
                )
                if len(event["details"]) >= MAX_DETAIL_LINES:
                    break
            if not event["details"]:
                # Every event must have at least one line in its Details view.
                fallback = clean_message or clean_title
                if fallback:
                    event["details"].append(
                        {
                            "level": "ERROR" if clean_kind == "error" else "INFO",
                            "message": fallback,
                            "ts": now,
                        }
                    )
            event["severity"] = severity_of(event["kind"], event["details"])
            self._events.append(event)
            self._prune()
            self._save()
            return event

    def list(self, *, after: int = 0, limit: int = 50, newest: bool = False) -> list[dict]:
        """Return up to ``limit`` events newer than ``after``.

        ``newest`` selects the tail (used for the initial bell history); polling
        uses the head so a burst larger than one page is not skipped.
        """
        with self._lock:
            self._load()
            self._prune()
            events = [e for e in self._events if int(e.get("id") or 0) > after]
            # Recompute on read so events written by older versions are annotated
            # too, and a rule change applies to all history.
            for event in events:
                event["severity"] = severity_of(event.get("kind"), event.get("details"))
            count = max(1, min(limit, MAX_EVENTS))
            return events[-count:] if newest else events[:count]

    def clear(self) -> None:
        with self._lock:
            self._load()
            self._events = []
            self._save()
