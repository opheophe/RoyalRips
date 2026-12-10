"""In-process background jobs with progress, cancellation and results.

The fetch pipeline is blocking (HTTP + sleeps), so it runs in a daemon thread
while the browser polls ``GET /api/jobs/{id}``. Only one fetch may run at a time
to keep the XML writers and the Royal Road requests predictable.
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field

from .. import http, logs
from ..epub import fetch_chapter as epub_fetch_chapter, generate_epub
from ..fetch import FetchJob, FetchResult
from ..models import Book, Chapter
from ..storage import BooksManager, ChaptersManager
from .notifications import NotificationStore

MAX_JOBS = 60


@dataclass
class Job:
    id: str
    kind: str
    status: str = "running"  # running | done | failed | cancelled
    phase: str = ""
    current: int = 0
    total: int = 0
    label: str = ""
    eta_seconds: float | None = None
    detail: str = ""
    started: float = field(default_factory=time.time)
    finished: float | None = None
    result: dict = field(default_factory=dict)
    error: str = ""
    logs: list[dict] = field(default_factory=list)
    published: bool = False
    cancel: threading.Event = field(default_factory=threading.Event, repr=False)

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "phase": self.phase,
            "current": self.current,
            "total": self.total,
            "label": self.label,
            "eta_seconds": self.eta_seconds,
            "detail": self.detail,
            "started": self.started,
            "finished": self.finished,
            "elapsed": (self.finished or time.time()) - self.started,
            "result": self.result,
            "error": self.error,
        }


class JobRegistry:
    def __init__(
        self,
        books: BooksManager,
        chapters: ChaptersManager,
        notifications: NotificationStore,
    ):
        self.books = books
        self.chapters = chapters
        self.notifications = notifications
        self._lock = threading.RLock()
        self._jobs: dict[str, Job] = {}
        self._active_fetch: str | None = None
        self.session_fetched: set[str] = set()

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def list(self) -> list[dict]:
        with self._lock:
            return [job.as_dict() for job in self._jobs.values()]

    def _active_unlocked(self) -> Job | None:
        """Return the job holding the single active slot (``_lock`` held)."""
        if self._active_fetch is None:
            return None
        job = self._jobs.get(self._active_fetch)
        if job is None:
            # The record was pruned; do not keep the slot blocked forever.
            self._active_fetch = None
            return None
        return job

    def active_fetch(self) -> Job | None:
        with self._lock:
            return self._active_unlocked()

    def _claim(self, kind: str, total: int) -> Job:
        """Atomically take the active slot, or refuse if one is already held."""
        with self._lock:
            if self._active_unlocked() is not None:
                raise RuntimeError("A job is already running")
            job = Job(id=uuid.uuid4().hex, kind=kind, total=total)
            self._jobs[job.id] = job
            self._active_fetch = job.id
            self._prune()
            return job

    def _release(self, job: Job) -> None:
        """Free the slot for ``job`` only; never clear a newer job's slot."""
        with self._lock:
            if self._active_fetch == job.id:
                self._active_fetch = None

    def _start(self, job: Job, target, args: tuple) -> Job:
        thread = threading.Thread(target=target, args=args, daemon=True)
        try:
            thread.start()
        except Exception as exc:  # pragma: no cover - defensive
            with self._lock:
                job.status = "failed"
                job.error = f"could not start worker: {exc}"
                job.finished = time.time()
            self._release(job)
            raise RuntimeError("Could not start the job") from exc
        return job

    def _prune(self) -> None:
        """Keep the job dictionary bounded; called with ``_lock`` held."""
        if len(self._jobs) <= MAX_JOBS:
            return
        finished = [
            (job_id, job)
            for job_id, job in self._jobs.items()
            if job.status != "running"
        ]
        finished.sort(key=lambda item: item[1].finished or item[1].started)
        for job_id, _ in finished[: max(0, len(self._jobs) - MAX_JOBS)]:
            self._jobs.pop(job_id, None)

    def _log(self, job: Job, level: str, message: str, *, ts: float | None = None) -> None:
        """Record a line for the notification detail view."""
        line = {
            "level": level.upper(),
            "message": str(message),
            "ts": time.time() if ts is None else float(ts),
        }
        with self._lock:
            job.logs.append(line)
            if len(job.logs) > 200:
                del job.logs[:-200]

    def cancel(self, job_id: str) -> bool:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status != "running":
                return False
            job.cancel.set()
            job.detail = "Cancelling…"
            return True

    def start_fetch(self, books: list[Book], delay_ms: int = 0) -> Job:
        http.configure(delay_ms)
        job = self._claim("fetch", len(books))
        return self._start(job, self._run_fetch, (job, list(books), delay_ms))

    def start_chapter_fetch(self, book: Book, chapters: list[Chapter], delay_ms: int = 0) -> Job:
        http.configure(delay_ms)
        job = self._claim("chapters", len(chapters))
        return self._start(job, self._run_chapter_fetch, (job, book, list(chapters)))

    # -- worker ----------------------------------------------------------

    def _run_fetch(self, job: Job, books: list[Book], delay_ms: int) -> None:
        logs.log_operation(f"Fetch started for {len(books)} book(s)", "Books")
        self._log(job, "INFO", f"Started check for {len(books)} book(s)")
        try:
            try:
                worker = FetchJob(
                    self.books,
                    self.chapters,
                    delay_ms,
                    should_cancel=job.cancel.is_set,
                    on_book_update=self._book_updated,
                )
                result = worker.run(books, on_progress=lambda p: self._on_progress(job, p))
            except Exception as exc:  # pragma: no cover - defensive
                with self._lock:
                    job.status = "failed"
                    job.error = str(exc)
                    job.finished = time.time()
                logs.log_error(f"fetch failed: {exc}")
                self._log(job, "ERROR", f"Fetch failed: {exc}")
                self._publish(job, result=None)
                return

            with self._lock:
                job.finished = time.time()
                job.status = "cancelled" if job.cancel.is_set() else "done"
                self.session_fetched |= result.session_fetched
            job.result = {
                "books_updated": result.books_updated,
                "books_deleted": result.books_deleted,
                "chapters_fetched": result.chapters_fetched,
                "chapters_failed": result.chapters_failed,
                "errors": [
                    {"book": error.book_id, "message": error.message, "ts": error.ts}
                    for error in result.errors
                ],
                "warnings": [
                    {"book": book_id, "message": message}
                    for book_id, message in result.warnings
                ],
            }
            for error in result.errors:
                logs.log_error(f"fetch [{error.book_id}]: {error.message}", ts=error.ts)
                self._log(job, "ERROR", f"[{error.book_id}] {error.message}", ts=error.ts)
            for book_id, message in result.warnings:
                logs.log_operation(f"fetch warning [{book_id}]: {message}", "Books")
                self._log(job, "WARN", f"[{book_id}] {message}")
            self._log(
                job,
                "INFO",
                f"Finished: {result.books_updated} book(s) updated, "
                f"{result.chapters_fetched} chapter(s) fetched, "
                f"{result.chapters_failed} failed, {result.books_deleted} deleted",
            )
            logs.log_operation(
                f"Fetch finished: {result.chapters_fetched} chapter(s), "
                f"{result.chapters_failed} failed, {result.books_deleted} deleted",
                "Books",
            )
            self._publish(job, result)
        finally:
            self._release(job)

    def _run_chapter_fetch(self, job: Job, book: Book, chapters: list[Chapter]) -> None:
        logs.log_operation(f"Chapter fetch started for {book.title or book.id}", "Books")
        self._log(job, "INFO", f"Started chapter fetch for {book.title or book.id} ({len(chapters)} chapter(s))")
        fetched = 0
        failed = 0
        errors: list[str] = []
        ok_urls: set[str] = set()
        try:
            for index, chapter in enumerate(chapters):
                if job.cancel.is_set():
                    break
                job.phase = "chapters"
                job.current = index
                job.total = len(chapters)
                job.label = chapter.name
                reason = ""
                try:
                    content = epub_fetch_chapter(chapter.url, book.id, chapter.url, self.chapters)
                except Exception as exc:
                    content = None
                    reason = str(exc) or "unknown error"
                if content is None:
                    failed += 1
                    message = f"Could not fetch chapter {chapter.name}: {reason or 'could not be fetched'}"
                    errors.append(f"{chapter.name}: {reason or 'could not be fetched'}")
                    job.detail = "failed"
                    self._log(job, "ERROR", message)
                    logs.log_error(message)
                else:
                    fetched += 1
                    ok_urls.add(chapter.url)
                    job.detail = "ok"
                    self._log(job, "INFO", f"Fetched chapter: {chapter.name}")
                    logs.log_operation(f"Fetched chapter: {chapter.name}", "Books")

            stored = self.chapters.get_chapters(book.id)
            for item in stored:
                if item.url in ok_urls:
                    item.fetched = True
            self.chapters.save_chapters(book.id, stored)
            book.recount(stored)
            generate_epub(book.id, stored, book, self.chapters)
            self.books.update_book(book)

            with self._lock:
                job.finished = time.time()
                job.status = "cancelled" if job.cancel.is_set() else "done"
            job.result = {
                "chapters_fetched": fetched,
                "chapters_failed": failed,
                "errors": errors,
            }
            self._log(
                job,
                "INFO",
                f"Finished: {fetched} chapter(s) fetched" + (f", {failed} failed" if failed else ""),
            )
            logs.log_operation(
                f"Chapter fetch finished for {book.title or book.id}: "
                f"{fetched} fetched, {failed} failed",
                "Books",
            )
            self._publish_chapter(job, book, fetched, failed, errors)
        except Exception as exc:  # pragma: no cover - defensive
            with self._lock:
                job.status = "failed"
                job.error = str(exc)
                job.finished = time.time()
            logs.log_error(f"chapter fetch {book.id}: {exc}")
            self._log(job, "ERROR", f"Chapter fetch failed: {exc}")
            if self._claim_publish(job):
                self.notifications.publish(
                    "error",
                    "Chapter fetch failed",
                    str(exc),
                    page=f"/chapters?book={book.id}",
                    details=list(job.logs),
                )
        finally:
            self._release(job)

    def _on_progress(self, job: Job, progress) -> None:
        job.phase = progress.phase
        job.current = progress.current
        job.total = progress.total
        job.label = progress.label
        job.eta_seconds = progress.eta_seconds
        if progress.detail:
            job.detail = progress.detail
        if progress.phase == "list":
            message = f"Checked {progress.label or 'book'}: {progress.detail or 'no new chapters'}"
            self._log(job, "INFO", message)
            logs.log_operation(message, "Books")
        elif progress.phase == "chapters":
            level = "ERROR" if progress.outcome == "failed" else "INFO"
            verb = "Fetched" if progress.outcome != "failed" else "Failed to fetch"
            message = f"{verb}: {progress.label or 'chapter'}"
            self._log(job, level, message)
            if progress.outcome == "failed":
                logs.log_error(message)
            else:
                logs.log_operation(f"{verb} chapter: {progress.label or 'chapter'}", "Books")
        elif progress.phase == "save":
            message = f"{progress.label or 'Book'}: {progress.detail or 'EPUB generated'}"
            self._log(job, "INFO", message)
            logs.log_operation(message, "Books")

    def _book_updated(self, book: Book) -> None:
        # The API reads from XML on each request, so nothing to cache.
        return None

    def _claim_publish(self, job: Job) -> bool:
        """Make sure a single job can only ever publish one notification."""
        with self._lock:
            if job.published:
                return False
            job.published = True
            return True

    def _publish(self, job: Job, result: FetchResult | None) -> None:
        if not self._claim_publish(job):
            return
        details = list(job.logs)
        if result is None:
            self.notifications.publish(
                "error",
                "Check and fetch failed",
                job.error or "The fetch stopped unexpectedly.",
                page="/books",
                details=details,
            )
            return
        if job.status == "cancelled":
            self.notifications.publish(
                "warning",
                "Check and fetch cancelled",
                f"{result.chapters_fetched} chapter(s) fetched before cancelling.",
                page="/books",
                details=details,
            )
            return
        parts = [
            f"{result.books_updated} book(s) updated",
            f"{result.chapters_fetched} chapter(s) fetched",
        ]
        if result.books_deleted:
            parts.append(f"{result.books_deleted} book(s) marked Deleted")
        if result.chapters_failed:
            parts.append(f"{result.chapters_failed} chapter(s) failed")
        if result.warnings:
            parts.append(f"{len(result.warnings)} warning(s)")
        if result.errors:
            parts.append(f"{len(result.errors)} error(s)")
        if result.errors:
            kind = "error"
            title = "Check and fetch finished with errors"
        elif result.warnings:
            kind = "warning"
            title = "Check and fetch finished with warnings"
        else:
            kind = "success"
            title = "Check and fetch finished"
        self.notifications.publish(
            kind,
            title,
            ", ".join(parts) + ".",
            page="/books",
            details=details,
        )

    def _publish_chapter(
        self, job: Job, book: Book, fetched: int, failed: int, errors: list[str]
    ) -> None:
        if not self._claim_publish(job):
            return
        self.notifications.publish(
            "warning" if failed else "success",
            "Chapter fetch finished",
            f"{fetched} chapter(s) fetched" + (f", {failed} failed." if failed else "."),
            page=f"/chapters?book={book.id}",
            details=list(job.logs),
        )
