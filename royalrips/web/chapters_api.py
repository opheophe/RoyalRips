"""Chapters tab API: list, fetch, hide, tag, rename, reorder, preview, reader."""

from __future__ import annotations

import asyncio
import mimetypes
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from ..epub import fetch_chapter as epub_fetch_chapter, generate_epub
from ..models import Chapter
from ..preview import format_preview
from ..scrape import BookGone, ScrapeError, fetch_chapters
from . import events
from .auth import require_login
from .deps import book_json, find_book, request_delay
from .reader import sanitize
from .state import get_state

router = APIRouter(prefix="/api/books/{book_id}", tags=["chapters"])

# Fetched chapter content waiting for the user to accept or reject it.
# Tokens live in-process and expire, which is fine for this single-user app.
_REFETCH_TTL = 900
_refetch_cache: dict[str, tuple[float, str, str, str]] = {}


def _prune_refetch_cache() -> None:
    now = time.time()
    for token, (stamp, *_rest) in list(_refetch_cache.items()):
        if now - stamp > _REFETCH_TTL:
            _refetch_cache.pop(token, None)


def _stored(state, book_id: str) -> list[Chapter]:
    return state.chapters.get_chapters(book_id)


def _by_url(chapters: list[Chapter]) -> dict[str, Chapter]:
    return {ch.url: ch for ch in chapters}


def _refresh_book(state, book, stored: list[Chapter], *, epub: bool = False) -> None:
    book.recount(stored)
    if epub:
        generate_epub(book.id, stored, book, state.chapters)
    state.books.update_book(book)


def _chapter_urls(payload: dict) -> list[str]:
    urls = payload.get("urls") or []
    if isinstance(urls, str):
        urls = [urls]
    return [str(url) for url in urls if str(url).strip()]


def _sanitize(state, book_id: str, raw: str) -> str:
    return sanitize(book_id, raw)


@router.get("/chapters")
async def list_chapters(book_id: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    book = find_book(state, book_id)
    return JSONResponse({"ok": True, "book": book_json(state, book, include_chapters=True)})


@router.post("/chapters/list")
async def fetch_list(book_id: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    book = find_book(state, book_id)
    try:
        fetched = await asyncio.to_thread(fetch_chapters, book.url)
    except BookGone:
        book.badge = "Deleted"
        book.status = "Inactive"
        state.books.update_book(book)
        event = events.record(
            state,
            "warning",
            "Book deleted",
            f"Royal Road returned 404 for {book.title or book.url}.",
            page="/books",
            details=[
                f"Royal Road returned 404 for {book.title or book.url} ({book.id}).",
                "The book was marked Deleted and set to Inactive; local files were kept.",
            ],
        )
        return JSONResponse(
            {
                "ok": False,
                "deleted": True,
                "detail": "Royal Road returned 404; the book is marked Deleted",
                "notification": event,
            },
            status_code=410,
        )
    except ScrapeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    if fetched:
        state.chapters.merge_chapters(book.id, fetched)
    stored = _stored(state, book.id)
    from ..fetch import update_last_server_update

    update_last_server_update(book, stored)
    _refresh_book(state, book, stored)
    events.record(
        state,
        "success",
        "Chapter list refreshed",
        book.title or book.id,
        page=f"/chapters?book={book.id}",
        details=[
            f"Read {len(fetched)} chapter(s) from Royal Road.",
            f"The book now has {len(stored)} chapter record(s).",
        ],
        notify=False,
    )
    return JSONResponse({"ok": True, "book": book_json(state, book, include_chapters=True)})


@router.post("/chapters/fetch")
async def fetch_chapters_route(book_id: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    book = find_book(state, book_id)
    payload = await request.json()
    urls = set(_chapter_urls(payload))
    stored = _stored(state, book.id)
    targets = [ch for ch in stored if ch.url in urls] if urls else list(stored)
    if not targets:
        raise HTTPException(status_code=400, detail="No chapters selected")
    try:
        job = state.jobs.start_chapter_fetch(book, targets, request_delay(state, payload))
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return JSONResponse({"ok": True, "job": job.as_dict()}, status_code=202)


@router.post("/chapters/hide")
async def hide_chapters(book_id: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    book = find_book(state, book_id)
    payload = await request.json()
    urls = _chapter_urls(payload)
    hidden = bool(payload.get("hidden", True))
    if urls:
        state.chapters.set_hidden(book.id, urls, hidden=hidden)
    stored = _stored(state, book.id)
    _refresh_book(state, book, stored, epub=True)
    events.record(
        state,
        "success",
        "Chapters hidden" if hidden else "Chapters visible",
        book.title or book.id,
        page=f"/chapters?book={book.id}",
        details=[
            f"{'Hid' if hidden else 'Showed'} {len(urls)} chapter(s) for {book.title or book.id}.",
            "The EPUB was rebuilt.",
        ],
        notify=False,
    )
    return JSONResponse({"ok": True, "book": book_json(state, book, include_chapters=True)})


@router.post("/chapters/tag")
async def tag_chapters(book_id: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    book = find_book(state, book_id)
    payload = await request.json()
    urls = set(_chapter_urls(payload))
    tag = str(payload.get("tag") or "").strip()
    stored = _stored(state, book.id)
    for chapter in stored:
        if chapter.url in urls:
            chapter.tag = tag
    state.chapters.save_chapters(book.id, stored)
    events.record(
        state,
        "success",
        "Tag applied" if tag else "Tag cleared",
        book.title or book.id,
        page=f"/chapters?book={book.id}",
        details=[
            f"{'Tagged' if tag else 'Cleared the tag for'} {len(urls)} chapter(s) for {book.title or book.id}.",
            f"Tag: {tag}" if tag else "No tag remains on the selected chapters.",
        ],
        notify=False,
    )
    return JSONResponse({"ok": True, "book": book_json(state, book, include_chapters=True)})


@router.post("/chapters/rename")
async def rename_chapter(book_id: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    book = find_book(state, book_id)
    payload = await request.json()
    url = str(payload.get("url") or "")
    name = str(payload.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="A chapter name is required")
    stored = _stored(state, book.id)
    old_name = ""
    for chapter in stored:
        if chapter.url == url:
            old_name = chapter.name
            chapter.name = name
            break
    else:
        raise HTTPException(status_code=404, detail="Chapter not found")
    state.chapters.save_chapters(book.id, stored)
    events.record(
        state,
        "success",
        "Chapter renamed",
        name,
        page=f"/chapters?book={book.id}",
        details=[
            f"Renamed {old_name or 'chapter'} to {name} in {book.title or book.id}.",
        ],
        notify=False,
    )
    return JSONResponse({"ok": True, "book": book_json(state, book, include_chapters=True)})


@router.post("/chapters/reorder")
async def reorder_chapters(book_id: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    book = find_book(state, book_id)
    payload = await request.json()
    urls = _chapter_urls(payload)
    stored = _stored(state, book.id)
    by_url = _by_url(stored)
    ordered = [by_url[url] for url in urls if url in by_url]
    ordered.extend(ch for ch in stored if ch.url not in set(urls))
    state.chapters.save_chapters(book.id, ordered)
    _refresh_book(state, book, ordered, epub=True)
    events.record(
        state,
        "success",
        "Chapters reordered",
        book.title or book.id,
        page=f"/chapters?book={book.id}",
        details=[f"Reordered {len(urls)} chapter(s) in {book.title or book.id} and rebuilt the EPUB."],
        notify=False,
    )
    return JSONResponse({"ok": True, "book": book_json(state, book, include_chapters=True)})


@router.delete("/chapters")
async def delete_chapters(book_id: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    book = find_book(state, book_id)
    payload = await request.json()
    urls = set(_chapter_urls(payload))
    if not urls:
        raise HTTPException(status_code=400, detail="No chapters selected")
    stored = _stored(state, book.id)
    deleting = [ch for ch in stored if ch.url in urls]
    names = [ch.name or ch.url for ch in deleting]
    remaining = [ch for ch in stored if ch.url not in urls]
    for url in urls:
        state.chapters.delete_chapter_html(book.id, url)
    state.chapters.save_chapters(book.id, remaining)
    _refresh_book(state, book, remaining, epub=True)
    event = events.record(
        state,
        "success",
        "Chapters deleted",
        book.title or book.id,
        page=f"/chapters?book={book.id}",
        details=[
            f"Deleted {len(deleting)} chapter(s) from {book.title or book.id}:",
            *names[:20],
            *(["…and {} more.".format(len(names) - 20)] if len(names) > 20 else []),
            "Their HTML files were removed and the EPUB was rebuilt.",
        ],
    )
    return JSONResponse(
        {"ok": True, "book": book_json(state, book, include_chapters=True), "notification": event}
    )


@router.get("/chapters/preview")
async def preview_chapter(
    book_id: str, url: str, request: Request, user: str = Depends(require_login)
):
    state = get_state(request)
    book = find_book(state, book_id)
    raw = state.chapters.load_chapter_html(book.id, url)
    if raw is None:
        chapter = next((ch for ch in _stored(state, book.id) if ch.url == url), None)
        if chapter is None:
            raise HTTPException(status_code=404, detail="Chapter not found")
        try:
            raw = await asyncio.to_thread(epub_fetch_chapter, url, book.id, url, state.chapters)
        except ScrapeError as exc:
            raise HTTPException(status_code=502, detail=str(exc))
        if raw is None:
            raise HTTPException(status_code=404, detail="Chapter content is not available yet")
    segments = [{"text": text, "tags": sorted(tags)} for text, tags in format_preview(raw)]
    return JSONResponse({"ok": True, "segments": segments})


@router.post("/chapters/refetch")
async def refetch_chapter(book_id: str, request: Request, user: str = Depends(require_login)):
    """Fetch a chapter again and return both versions for comparison."""
    state = get_state(request)
    book = find_book(state, book_id)
    payload = await request.json()
    url = str(payload.get("url") or "")
    if not url:
        raise HTTPException(status_code=400, detail="A chapter URL is required")
    stored = _stored(state, book.id)
    if not any(ch.url == url for ch in stored):
        raise HTTPException(status_code=404, detail="Chapter not found")
    old_raw = state.chapters.load_chapter_html(book.id, url) or ""
    try:
        new_raw = await asyncio.to_thread(
            epub_fetch_chapter, url, book.id, url, state.chapters, save=False
        )
    except ScrapeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    if new_raw is None:
        raise HTTPException(status_code=502, detail="Royal Road did not return a chapter body")
    _prune_refetch_cache()
    token = uuid.uuid4().hex
    _refetch_cache[token] = (time.time(), book.id, url, new_raw)
    return JSONResponse({
        "ok": True,
        "token": token,
        "changed": new_raw != old_raw,
        "old_html": _sanitize(state, book.id, old_raw),
        "new_html": _sanitize(state, book.id, new_raw),
    })


@router.post("/chapters/refetch/accept")
async def accept_refetch(book_id: str, request: Request, user: str = Depends(require_login)):
    """Replace a chapter with the content that was just fetched."""
    state = get_state(request)
    book = find_book(state, book_id)
    payload = await request.json()
    token = str(payload.get("token") or "")
    entry = _refetch_cache.pop(token, None)
    if entry is None:
        raise HTTPException(status_code=410, detail="The fetched preview expired; refetch the chapter")
    stamp, cached_book, url, raw = entry
    if cached_book != book.id or time.time() - stamp > _REFETCH_TTL:
        raise HTTPException(status_code=410, detail="The fetched preview expired; refetch the chapter")
    stored = _stored(state, book.id)
    chapter = next((ch for ch in stored if ch.url == url), None)
    if chapter is None:
        raise HTTPException(status_code=404, detail="Chapter not found")
    state.chapters.save_chapter_html(book.id, url, raw)
    chapter.fetched = True
    state.chapters.save_chapters(book.id, stored)
    _refresh_book(state, book, stored, epub=True)
    events.record(
        state,
        "success",
        "Chapter replaced",
        chapter.name or chapter.url,
        page=f"/chapters?book={book.id}",
        details=[f"Replaced {chapter.name or chapter.url} with the new fetch and rebuilt the EPUB."],
        notify=False,
    )
    return JSONResponse({"ok": True, "book": book_json(state, book, include_chapters=True)})


@router.get("/chapters/content")
async def chapter_content(
    book_id: str, url: str, request: Request, user: str = Depends(require_login)
):
    state = get_state(request)
    book = find_book(state, book_id)
    raw = state.chapters.load_chapter_html(book.id, url)
    if raw is None:
        chapter = next((ch for ch in _stored(state, book.id) if ch.url == url), None)
        if chapter is None:
            raise HTTPException(status_code=404, detail="Chapter not found")
        try:
            raw = await asyncio.to_thread(epub_fetch_chapter, url, book.id, url, state.chapters)
        except ScrapeError as exc:
            raise HTTPException(status_code=502, detail=str(exc))
        if raw is None:
            raise HTTPException(status_code=404, detail="Chapter content is not available yet")
    return JSONResponse({"ok": True, "html": _sanitize(state, book.id, raw)})


@router.put("/chapters/content")
async def save_chapter_content(book_id: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    book = find_book(state, book_id)
    payload = await request.json()
    url = str(payload.get("url") or "")
    html = str(payload.get("html") or "")
    if not url:
        raise HTTPException(status_code=400, detail="A chapter URL is required")
    stored = _stored(state, book.id)
    chapter = next((ch for ch in stored if ch.url == url), None)
    if chapter is None:
        raise HTTPException(status_code=404, detail="Chapter not found")
    state.chapters.save_chapter_html(book.id, url, html)
    chapter.fetched = True
    state.chapters.save_chapters(book.id, stored)
    _refresh_book(state, book, stored, epub=True)
    events.record(
        state,
        "success",
        "Chapter saved",
        chapter.name or chapter.url,
        page=f"/chapters?book={book.id}",
        details=[f"Saved edited content for {chapter.name or chapter.url} and rebuilt the EPUB."],
        notify=False,
    )
    return JSONResponse({"ok": True, "book": book_json(state, book, include_chapters=True)})


@router.get("/images/{filename}")
async def chapter_image(
    book_id: str, filename: str, request: Request, user: str = Depends(require_login)
):
    state = get_state(request)
    book = find_book(state, book_id)
    if Path(filename).name != filename:
        raise HTTPException(status_code=400, detail="Invalid image name")
    path = state.chapters.image_dir(book.id) / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Image not found")
    media_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    return FileResponse(path, media_type=media_type)
