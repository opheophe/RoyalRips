"""Small helpers shared by the JSON routers."""

from __future__ import annotations

from fastapi import HTTPException

from ..models import Book, Chapter
from ..settings import get_int, load_settings
from ..storage import ChaptersManager
from .state import AppState


def find_book(state: AppState, book_id: str) -> Book:
    book = state.books.get_book(book_id)
    if book is None:
        raise HTTPException(status_code=404, detail="Book not found")
    return book


def clean_tags(value) -> list[str]:
    if isinstance(value, str):
        parts = value.replace("\n", ",").split(",")
    elif isinstance(value, (list, tuple)):
        parts = [str(v) for v in value]
    else:
        parts = []
    result: list[str] = []
    for part in parts:
        tag = part.strip()
        if tag and tag not in result:
            result.append(tag)
    return result


def request_delay(state: AppState, payload: dict) -> int:
    """Delay between requests, falling back to the value from Settings.ini."""
    value = payload.get("delay")
    if value is None:
        settings = load_settings(state.config.settings_file)
        value = get_int(settings, "Window", "delay", 2000)
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def chapter_filename(chapters: ChaptersManager, book_id: str, chapter_url: str) -> str:
    return chapters._url_to_filename(chapter_url)


def chapter_json(chapters: ChaptersManager, book_id: str, chapter: Chapter) -> dict:
    filename = chapter_filename(chapters, book_id, chapter.url)
    path = chapters.chapter_html_dir(book_id) / filename
    return {
        "name": chapter.name,
        "date": chapter.date,
        "url": chapter.url,
        "hidden": chapter.hidden,
        "fetched": chapter.fetched,
        "tag": chapter.tag,
        "filename": filename,
        "has_html": path.is_file(),
    }


def _cover_url(state: AppState, book: Book) -> str:
    """Cover URL with a version so a new upload busts the browser cache."""
    if not book.has_cover:
        return ""
    path = state.books.book_dir(book.id) / "cover.jpg"
    try:
        version = path.stat().st_mtime_ns
    except OSError:
        version = 0
    return f"/api/books/{book.id}/cover?v={version}"


def book_json(state: AppState, book: Book, *, include_chapters: bool = False) -> dict:
    payload = {
        "id": book.id,
        "url": book.url,
        "title": book.title,
        "author": book.author,
        "chapters_fetched": book.chapters_fetched,
        "chapters_found": book.chapters_found,
        "chapters_hidden": book.chapters_hidden,
        "tags": list(book.tags),
        "status": book.status,
        "badge": book.badge,
        "has_cover": book.has_cover,
        "last_server_update": book.last_server_update,
        "session_fetched": book.id in state.jobs.session_fetched,
        "cover_url": _cover_url(state, book),
    }
    if include_chapters:
        stored = state.chapters.get_chapters(book.id)
        payload["chapters"] = [chapter_json(state.chapters, book.id, ch) for ch in stored]
    return payload
