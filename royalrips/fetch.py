"""The one fetch pipeline shared by the GUI and the headless entrypoint."""

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

from . import http
from .epub import fetch_chapter as epub_fetch_chapter, generate_epub
from .models import Book, Chapter
from .scrape import BookGone, BookPage, fetch_book_page
from .storage import BooksManager, ChaptersManager


def format_eta(seconds: float) -> str:
    if seconds < 60:
        return f"{int(seconds)}s"
    m = int(seconds // 60)
    s = int(seconds % 60)
    return f"{m}m {s}s"


def update_last_server_update(book: Book, chapters: list[Chapter]) -> bool:
    dates = [ch.date for ch in chapters if ch.date]
    latest = max(dates) if dates else ""
    if latest == book.last_server_update:
        return False
    book.last_server_update = latest
    return True


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Progress:
    phase: str  # "list" | "chapters" | "save"
    current: int
    total: int
    label: str = ""
    eta_seconds: float | None = None
    outcome: str | None = None  # "ok" | "failed" | "skipped"
    elapsed: float | None = None
    detail: str | None = None


@dataclass
class FetchError:
    """A failure with the time it actually happened."""

    book_id: str
    message: str
    ts: float = field(default_factory=time.time)

    def __iter__(self):
        # Keeps the historical ``(book_id, message)`` unpacking working.
        yield self.book_id
        yield self.message


@dataclass
class FetchResult:
    books_updated: int = 0
    books_deleted: int = 0
    chapters_fetched: int = 0
    chapters_failed: int = 0
    errors: list[FetchError] = field(default_factory=list)
    warnings: list[tuple[str, str]] = field(default_factory=list)
    session_fetched: set[str] = field(default_factory=set)


class FetchJob:
    """Check books for new chapters, fetch missing chapters, regenerate EPUBs.

    Fetchers are injectable so tests do not touch the network. Pacing lives in
    :mod:`royalrips.http`, which gates every request (book pages, chapters and
    images alike) to the configured delay.
    """

    def __init__(
        self,
        books: BooksManager,
        chapters: ChaptersManager,
        delay_ms: int = 0,
        *,
        should_cancel: Callable[[], bool] = lambda: False,
        page_fetcher: Callable[[str], BookPage] = fetch_book_page,
        chapter_fetcher: Callable[..., str | None] = epub_fetch_chapter,
        epub_writer: Callable[..., object] = generate_epub,
        on_book_update: Callable[[Book], None] | None = None,
    ):
        self.books = books
        self.chapters = chapters
        self.delay_ms = delay_ms
        self.should_cancel = should_cancel
        self.page_fetcher = page_fetcher
        self.chapter_fetcher = chapter_fetcher
        self.epub_writer = epub_writer
        self.on_book_update = on_book_update

        # Every request this job makes is paced by the shared HTTP gate.
        http.configure(delay_ms)

        self._list_times: list[float] = []
        self._fetch_times: list[float] = []

    def run(self, targets, on_progress: Callable[[Progress], None] | None = None) -> FetchResult:
        books = list(targets)
        result = FetchResult()
        if not books:
            return result

        self._phase_lists(books, result, on_progress)
        book_chapters, books_with_fetches = self._phase_chapters(books, result, on_progress)
        self._phase_save(books, book_chapters, books_with_fetches, result, on_progress)
        return result

    # -- phases ----------------------------------------------------------

    def _phase_lists(self, books, result, on_progress):
        for index, book in enumerate(books):
            if self.should_cancel():
                return
            before = len(self.chapters.get_chapters(book.id))

            started = time.monotonic()
            gone = False
            list_failed = False
            info: dict = {}
            try:
                page = self.page_fetcher(book.url)
                fetched = list(page.chapters)
                info = page.info
            except BookGone:
                fetched = []
                gone = True
            except Exception as exc:
                fetched = []
                list_failed = True
                result.errors.append(
                    FetchError(
                        book.id,
                        f"chapter list: {exc}; no chapters were checked for this book",
                    )
                )
            self._list_times.append(time.monotonic() - started)
            if self.should_cancel():
                return

            detail = None
            if gone:
                self._mark_deleted(book, result)
                detail = "Book no longer exists (404/410)"
            elif list_failed:
                detail = "chapter list failed"
            else:
                if fetched:
                    self.chapters.merge_chapters(book.id, fetched)
                stored = self.chapters.get_chapters(book.id)
                if len(stored) > before:
                    result.books_updated += 1
                    detail = f"{len(stored) - before} new chapter(s) found"
                    book.recount(stored)
                    book.modified_at = _now_iso()
                    self._save_book(book, result)

                server_changed = update_last_server_update(book, stored)
                info_changed = self._apply_info(book, info, result)
                if server_changed or info_changed:
                    self._save_book(book, result)
                self._notify(book)

            self._emit(
                on_progress,
                phase="list",
                current=index + 1,
                total=len(books),
                label=book.title,
                eta_seconds=self._eta(len(books) - index - 1, self._list_times),
                detail=detail,
            )

    def _phase_chapters(self, books, result, on_progress):
        book_chapters: dict[str, list[Chapter]] = {}
        all_to_fetch: list[tuple[Book, Chapter]] = []
        for book in books:
            stored = self.chapters.get_chapters(book.id)
            book_chapters[book.id] = stored
            all_to_fetch.extend((book, ch) for ch in stored if not ch.fetched)

        books_with_fetches: set[str] = set()
        if not all_to_fetch:
            return book_chapters, books_with_fetches

        for index, (book, chapter) in enumerate(all_to_fetch):
            if self.should_cancel():
                break
            started = time.monotonic()
            try:
                content = self.chapter_fetcher(chapter.url, book.id, chapter.url, self.chapters)
            except Exception as exc:
                content = None
                result.errors.append(FetchError(book.id, f"chapter {chapter.name}: {exc}"))
            elapsed = time.monotonic() - started
            self._fetch_times.append(elapsed)

            if content is not None:
                stored = book_chapters[book.id]
                for candidate in stored:
                    if candidate.url == chapter.url:
                        candidate.fetched = True
                        break
                book.recount(stored)
                books_with_fetches.add(book.id)
                result.session_fetched.add(book.id)
                result.chapters_fetched += 1
                outcome = "ok"
                self._notify(book)
            else:
                result.chapters_failed += 1
                outcome = "failed"

            self._emit(
                on_progress,
                phase="chapters",
                current=index + 1,
                total=len(all_to_fetch),
                label=chapter.name,
                eta_seconds=self._eta(len(all_to_fetch) - index - 1, self._fetch_times),
                outcome=outcome,
                elapsed=elapsed,
            )

        return book_chapters, books_with_fetches

    def _phase_save(self, books, book_chapters, books_with_fetches, result, on_progress):
        saved = 0
        for book in books:
            if book.id not in books_with_fetches:
                continue
            stored = book_chapters[book.id]
            self.chapters.save_chapters(book.id, stored)
            detail = "EPUB generated"
            try:
                epub_path = self.epub_writer(book.id, stored, book, self.chapters)
                if not epub_path:
                    detail = "EPUB skipped"
            except Exception as exc:
                detail = f"EPUB error: {exc}"
                result.errors.append(FetchError(book.id, detail))

            book.modified_at = _now_iso()
            self._save_book(book, result)
            result.session_fetched.add(book.id)
            self._notify(book)
            saved += 1
            self._emit(
                on_progress,
                phase="save",
                current=saved,
                total=len(books_with_fetches),
                label=book.title,
                detail=detail,
            )

    # -- helpers ---------------------------------------------------------

    def _save_book(self, book, result):
        try:
            self.books.update_book(book)
        except RuntimeError as exc:
            result.errors.append(FetchError(book.id, f"save book: {exc}"))

    def _apply_info(self, book, info, result) -> bool:
        changed = False
        if info.get("badge") and info["badge"] != book.badge:
            book.badge = info["badge"]
            changed = True
        if info.get("tags") and info["tags"] != book.tags:
            book.tags = info["tags"]
            changed = True
        if not changed and not info.get("badge") and not info.get("tags"):
            result.warnings.append(
                (
                    book.id,
                    "book info: could not read badge/tags from the book page; "
                    "they were left unchanged",
                )
            )
        return changed

    def _mark_deleted(self, book, result):
        if book.badge == "Deleted" and book.status == "Inactive":
            return
        book.badge = "Deleted"
        book.status = "Inactive"
        book.modified_at = _now_iso()
        result.books_deleted += 1
        self._save_book(book, result)

    def _notify(self, book):
        if self.on_book_update is not None:
            self.on_book_update(book)

    def _eta(self, remaining: int, times: list[float]) -> float | None:
        if remaining <= 0:
            return None
        average = sum(times) / len(times) if times else 0
        return remaining * (average + self.delay_ms / 1000)

    @staticmethod
    def _emit(on_progress, **fields):
        if on_progress is not None:
            on_progress(Progress(**fields))
