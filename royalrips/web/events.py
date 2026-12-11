"""Record user actions as log lines and as notification events.

Every state-changing action should leave a trail. This helper writes one or
more lines to the daily log file and, when requested, publishes a matching
notification whose Details view shows the same lines. That keeps the bell and
the Logs tab in sync instead of showing "No log lines were recorded".
"""

from __future__ import annotations

import time

from .. import logs

_KINDS = {"success", "error", "warning", "info"}

# Lines longer than this are not useful in a notification and would be clipped
# by NotificationStore anyway.
_MAX_LINE = 4000


def _line(message: object, level: str, ts: float) -> dict:
    return {
        "level": str(level or "INFO").upper(),
        "message": str(message or "")[:_MAX_LINE],
        "ts": float(ts),
    }


def record(
    state,
    kind: str,
    title: str,
    message: str = "",
    *,
    page: str = "",
    category: str = "Books",
    details: list | None = None,
    notify: bool = True,
) -> dict | None:
    """Log an event and optionally publish it to the notification store.

    ``details`` may contain strings or ``{"message", "level", "ts"}`` dicts.
    When it is empty, the title/message becomes the single log line, so an
    event is never recorded without a line to show.
    """
    kind = kind if kind in _KINDS else "info"
    now = time.time()
    default_level = "ERROR" if kind == "error" else "INFO"
    lines: list[dict] = []

    for item in details or []:
        if isinstance(item, dict):
            text = str(item.get("message") or "").strip()
            if not text:
                continue
            try:
                ts = float(item.get("ts"))
            except (TypeError, ValueError):
                ts = now
            lines.append(_line(text, item.get("level") or default_level, ts))
        else:
            text = str(item or "").strip()
            if text:
                lines.append(_line(text, default_level, now))

    if not lines:
        fallback = str(message or title or "").strip()
        if fallback:
            lines.append(_line(fallback, default_level, now))

    for line in lines:
        text = f"{title}: {line['message']}" if title else line["message"]
        if kind == "error":
            logs.log_error(text, ts=line["ts"])
            if category != "Events":
                logs.log_operation(f"{text} [error]", "Events")
        else:
            logs.log_operation(text, category)
            if category != "Events":
                # Keep a single audit trail of every user action as well.
                logs.log_operation(text, "Events")

    if not notify:
        return None
    return state.notifications.publish(
        kind,
        title,
        message or (lines[0]["message"] if lines else ""),
        page=page,
        details=lines,
    )
