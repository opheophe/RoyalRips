"""Scheduler — run fetch, backup and update checks on a schedule.

APScheduler keeps the timers in memory; the job definitions live in
``schedules.json`` under the data folder and are re-registered on startup.
Scheduled fetch runs use the same job registry (and therefore the same
progress, cancellation and notification path) as the buttons in the UI.
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from .. import logs
from ..backup import create_backup
from ..settings import get_int, load_settings
from .config import WebConfig
from .jobs import JobRegistry
from .notifications import NotificationStore

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
FREQUENCIES = ("minutes", "hours", "daily", "weekly", "launch")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _atomic_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


class SchedulerService:
    def __init__(
        self,
        *,
        books,
        chapters,
        jobs: JobRegistry,
        notifications: NotificationStore,
        config: WebConfig,
    ):
        self.books = books
        self.chapters = chapters
        self.jobs = jobs
        self.notifications = notifications
        self.config = config
        self.file = config.data_dir / "schedules.json"
        self.definitions: list[dict] = []
        self.last_runs: dict[str, dict] = {}
        self._load()
        # Only a brand-new install with no schedule file gets the recommended
        # defaults. Existing installs keep whatever they already have.
        if config.is_new and not self.file.exists():
            self._seed_defaults()
        try:
            tz = ZoneInfo(config.timezone)
        except Exception:
            tz = timezone.utc
        self.scheduler = AsyncIOScheduler(timezone=tz)
        self._started = False
        self._launch_tasks: set[asyncio.Task] = set()
        self._notified_update = ""

    # -- operations ------------------------------------------------------

    def operations(self) -> list[dict]:
        return [
            {
                "id": "fetch_all",
                "label": "Check and fetch all active books",
                "description": "Check every Active book for new chapters and fetch missing ones.",
                "tab": "Books",
                "needs_book": False,
            },
            {
                "id": "fetch_book",
                "label": "Check and fetch one book",
                "description": "Check a single book and fetch its missing chapters.",
                "tab": "Chapters",
                "needs_book": True,
            },
            {
                "id": "backup",
                "label": "Create a backup",
                "description": "Zip the library, settings and schedules into the Backups folder.",
                "tab": "Settings",
                "needs_book": False,
            },
            {
                "id": "check_updates",
                "label": "Check for updates",
                "description": "Look up the latest GitHub release for the About page.",
                "tab": "About",
                "needs_book": False,
            },
        ]

    def _operation(self, operation_id: str) -> dict | None:
        for operation in self.operations():
            if operation["id"] == operation_id:
                return operation
        return None

    # -- lifecycle -------------------------------------------------------

    def start(self) -> None:
        if self._started:
            return
        for definition in self.definitions:
            if definition.get("enabled", True):
                self._register(definition)
        self.scheduler.start()
        self._started = True
        # "On launch" schedules are not APScheduler timers: they run once per
        # server start, after the scheduler is ready.
        for definition in self.definitions:
            if definition.get("enabled", True) and definition.get("frequency") == "launch":
                self._schedule_launch(definition)

    def shutdown(self) -> None:
        if self._started:
            try:
                self.scheduler.shutdown(wait=False)
            except Exception:
                pass
            self._started = False

    def reschedule(self) -> None:
        """Recreate every timer after a timezone or definition change."""
        if not self._started:
            return
        for job in self.scheduler.get_jobs():
            try:
                self.scheduler.remove_job(job.id)
            except Exception:
                pass
        for definition in self.definitions:
            if definition.get("enabled", True):
                self._register(definition)

    def set_timezone(self, value: str) -> None:
        try:
            tz = ZoneInfo(value)
        except Exception:
            tz = timezone.utc
        try:
            self.scheduler.configure(timezone=tz)
        except Exception:
            pass
        self.reschedule()

    # -- persistence -----------------------------------------------------

    def _load(self) -> None:
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        jobs = data.get("jobs") if isinstance(data, dict) else None
        if isinstance(jobs, list):
            self.definitions = [j for j in jobs if isinstance(j, dict) and j.get("id") and j.get("operation")]
        last = data.get("last_runs") if isinstance(data, dict) else None
        if isinstance(last, dict):
            self.last_runs = last

    def _save(self) -> None:
        _atomic_json(self.file, {"jobs": self.definitions, "last_runs": self.last_runs})

    def reload(self) -> None:
        """Re-read schedules.json and re-register timers (after a backup import)."""
        self._load()
        self.reschedule()

    def _seed_defaults(self) -> None:
        """Write the recommended schedules for a brand-new install."""
        defaults = (
            {"operation": "backup", "frequency": "daily", "hour": 2, "minute": 0},
            {"operation": "fetch_all", "frequency": "daily", "hour": 3, "minute": 0},
            {"operation": "check_updates", "frequency": "minutes", "interval": 30},
        )
        try:
            self.definitions = [self._normalize(item) for item in defaults]
        except ValueError as exc:
            logs.log_error(f"scheduler: cannot seed default schedules: {exc}")
            return
        self._save()
        logs.log_scheduler("Seeded default schedules for a new install")

    # -- definitions -----------------------------------------------------

    def _normalize(self, payload: dict, existing: dict | None = None) -> dict:
        operation_id = str(payload.get("operation") or (existing or {}).get("operation") or "")
        operation = self._operation(operation_id)
        if operation is None:
            raise ValueError("Unknown operation")

        frequency = str(payload.get("frequency") or (existing or {}).get("frequency") or "daily")
        if frequency not in FREQUENCIES:
            raise ValueError("Unknown frequency")

        try:
            interval = int(payload.get("interval") or (existing or {}).get("interval") or 1)
        except (TypeError, ValueError):
            interval = 1
        interval = max(1, interval)

        try:
            hour = int(payload.get("hour", (existing or {}).get("hour", 3)))
        except (TypeError, ValueError):
            hour = 3
        try:
            minute = int(payload.get("minute", (existing or {}).get("minute", 0)))
        except (TypeError, ValueError):
            minute = 0
        hour = max(0, min(23, hour))
        minute = max(0, min(59, minute))

        weekday = str(payload.get("weekday", (existing or {}).get("weekday", "mon")))
        if weekday not in WEEKDAYS:
            weekday = "mon"

        book_id = str(payload.get("book_id") or (existing or {}).get("book_id") or "")
        if operation.get("needs_book") and not book_id:
            raise ValueError("Choose a book for this operation")

        return {
            "id": (existing or {}).get("id") or uuid.uuid4().hex[:12],
            "operation": operation_id,
            "book_id": book_id if operation.get("needs_book") else "",
            "frequency": frequency,
            "interval": interval,
            "hour": hour,
            "minute": minute,
            "weekday": weekday,
            "enabled": bool(payload.get("enabled", (existing or {}).get("enabled", True))),
            "created": (existing or {}).get("created") or _now_iso(),
        }

    def _trigger(self, definition: dict):
        frequency = definition["frequency"]
        if frequency == "minutes":
            return IntervalTrigger(minutes=definition["interval"])
        if frequency == "hours":
            return IntervalTrigger(hours=definition["interval"])
        if frequency == "daily":
            return CronTrigger(hour=definition["hour"], minute=definition["minute"])
        return CronTrigger(
            day_of_week=definition["weekday"],
            hour=definition["hour"],
            minute=definition["minute"],
        )

    def _register(self, definition: dict) -> None:
        if definition.get("frequency") == "launch":
            # Launch schedules have no timer; start() runs them once.
            return
        try:
            self.scheduler.add_job(
                self._fire,
                self._trigger(definition),
                id=definition["id"],
                args=[definition["id"]],
                replace_existing=True,
                coalesce=True,
                max_instances=1,
                misfire_grace_time=3600,
            )
        except Exception as exc:
            logs.log_error(f"scheduler: cannot register {definition.get('id')}: {exc}")

    def _schedule_launch(self, definition: dict) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = loop.create_task(self._fire(definition["id"]))
        self._launch_tasks.add(task)
        task.add_done_callback(self._launch_tasks.discard)

    # -- operations ------------------------------------------------------

    def _settings(self):
        return load_settings(self.config.settings_file)

    async def _create_backup(self) -> Path:
        settings = self._settings()
        keep = max(1, get_int(settings, "Backup", "keep", 3))
        path = await asyncio.to_thread(
            create_backup,
            {"cancel": False},
            settings_paths=[
                self.config.settings_file,
                self.config.config_file,
                self.config.data_dir / "schedules.json",
            ],
            books_dir=self.config.books_dir,
            backup_dir=self.config.backup_dir,
            keep=keep,
        )
        if path is None:
            raise RuntimeError("Backup failed")
        return path

    # -- public API ------------------------------------------------------

    def list(self) -> list[dict]:
        result = []
        for definition in self.definitions:
            operation = self._operation(definition["operation"]) or {}
            next_run = ""
            if self._started:
                job = self.scheduler.get_job(definition["id"])
                if job is not None and job.next_run_time is not None:
                    next_run = job.next_run_time.isoformat(timespec="seconds")
            last = self.last_runs.get(definition["id"], {})
            result.append(
                {
                    **definition,
                    "label": operation.get("label", definition["operation"]),
                    "description": operation.get("description", ""),
                    "tab": operation.get("tab", ""),
                    "next_run": next_run,
                    "last_run": last.get("finished", ""),
                    "last_status": last.get("status", ""),
                    "last_duration": last.get("duration"),
                    "last_message": last.get("message", ""),
                }
            )
        return result

    def add(self, payload: dict) -> dict:
        definition = self._normalize(payload)
        self.definitions.append(definition)
        self._save()
        if self._started and definition["enabled"]:
            self._register(definition)
        logs.log_scheduler(f"Added schedule {definition['operation']} ({definition['frequency']})")
        return definition

    def update(self, job_id: str, payload: dict) -> dict | None:
        for index, definition in enumerate(self.definitions):
            if definition["id"] == job_id:
                updated = self._normalize(payload, definition)
                self.definitions[index] = updated
                self._save()
                if self._started:
                    try:
                        self.scheduler.remove_job(job_id)
                    except Exception:
                        pass
                    if updated["enabled"]:
                        self._register(updated)
                logs.log_scheduler(f"Updated schedule {updated['operation']}")
                return updated
        return None

    def delete(self, job_id: str) -> bool:
        for index, definition in enumerate(self.definitions):
            if definition["id"] == job_id:
                self.definitions.pop(index)
                self.last_runs.pop(job_id, None)
                self._save()
                if self._started:
                    try:
                        self.scheduler.remove_job(job_id)
                    except Exception:
                        pass
                logs.log_scheduler(f"Deleted schedule {definition['operation']}")
                return True
        return False

    def run_now(self, job_id: str) -> bool:
        for definition in self.definitions:
            if definition["id"] == job_id:
                try:
                    loop = asyncio.get_running_loop()
                except RuntimeError:
                    loop = None
                if loop is not None:
                    loop.create_task(self._fire(job_id))
                else:
                    asyncio.run(self._fire(job_id))
                return True
        return False

    # -- execution -------------------------------------------------------

    async def _fire(self, job_id: str) -> None:
        definition = next((d for d in self.definitions if d["id"] == job_id), None)
        if definition is None:
            return
        started = time.time()
        status = "ok"
        message = ""
        silent = False
        if definition["operation"] != "check_updates":
            logs.log_scheduler(f"Running {definition['operation']}")
        try:
            message, silent = await self._run_operation(definition)
        except Exception as exc:
            status = "error"
            message = str(exc)
            logs.log_error(f"scheduler {definition['operation']}: {exc}")
        duration = round(time.time() - started, 2)
        self.last_runs[job_id] = {
            "finished": _now_iso(),
            "status": status,
            "duration": duration,
            "message": message,
        }
        self._save()
        if not silent:
            logs.log_scheduler(f"Finished {definition['operation']} in {duration}s: {message}")

    async def _run_operation(self, definition: dict) -> tuple[str, bool]:
        """Run one operation and return ``(message, silent)``.

        ``silent`` keeps a successful update check out of the Scheduler log and
        notifications, so the 30-minute check only speaks up when a release is
        actually available.
        """
        operation = definition["operation"]
        if operation == "fetch_all":
            active = [b for b in self.books.all_books() if b.status == "Active"]
            if not active:
                return "No active books to check.", False
            job = self.jobs.start_fetch(active, self._delay())
            return f"Started fetch job {job.id} for {len(active)} book(s).", False
        if operation == "fetch_book":
            book = self.books.get_book(definition.get("book_id", ""))
            if book is None:
                raise ValueError("The selected book no longer exists.")
            job = self.jobs.start_fetch([book], self._delay())
            return f"Started fetch job {job.id} for {book.title or book.id}.", False
        if operation == "backup":
            path = await self._create_backup()
            logs.log_backup(f"Created {path.name}")
            self.notifications.publish(
                "success",
                "Backup created",
                path.name,
                page="/settings",
            )
            return f"Created {path.name}.", False
        if operation == "check_updates":
            from .about import check_for_updates

            data = await check_for_updates()
            if data and data.get("update_available"):
                latest = str(data.get("latest") or "")
                if latest != self._notified_update:
                    self._notified_update = latest
                    self.notifications.publish(
                        "info",
                        "Update available",
                        f"RoyalRips {latest} is ready to install.",
                        page="/about",
                    )
                return f"Update available: {latest}.", False
            return "Already up to date.", True
        raise ValueError("Unknown operation")

    def _delay(self) -> int:
        settings = load_settings(self.config.settings_file)
        return get_int(settings, "Window", "delay", 2000)
