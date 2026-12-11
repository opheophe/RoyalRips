"""Editor tab API: browse chapter HTML files, load, preview and save them."""

from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from ..epub import fetch_chapter as epub_fetch_chapter, generate_epub
from ..scrape import ScrapeError
from . import events
from .auth import require_login
from .deps import book_json, find_book
from .reader import sanitize
from .state import get_state

router = APIRouter(prefix="/api/editor", tags=["editor"])


def _filename(value: str) -> str:
    name = str(value or "").strip()
    if not name or Path(name).name != name or not name.lower().endswith(".html"):
        raise HTTPException(status_code=400, detail="Invalid chapter file")
    return name


@router.get("/books")
async def editor_books(request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    books = sorted(state.books.all_books(), key=lambda b: (b.author.casefold(), b.title.casefold()))
    return JSONResponse({"ok": True, "books": [book_json(state, b) for b in books]})


@router.get("/files")
async def editor_files(book: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    item = find_book(state, book)
    stored = state.chapters.get_chapters(item.id)
    files = {path.name for path in state.chapters.list_chapter_html(item.id)}
    chapters = []
    for chapter in stored:
        filename = state.chapters._url_to_filename(chapter.url)
        chapters.append(
            {
                "name": chapter.name,
                "url": chapter.url,
                "filename": filename,
                "has_html": filename in files,
                "fetched": chapter.fetched,
                "hidden": chapter.hidden,
                "tag": chapter.tag,
                "date": chapter.date,
            }
        )
    known = {item["filename"] for item in chapters}
    orphans = sorted(files - known)
    return JSONResponse(
        {"ok": True, "book": book_json(state, item), "chapters": chapters, "orphans": orphans}
    )


@router.get("/file")
async def editor_file(
    book: str, filename: str, request: Request, user: str = Depends(require_login)
):
    state = get_state(request)
    item = find_book(state, book)
    name = _filename(filename)
    content = state.chapters.load_chapter_html_file(item.id, name)
    if content is None:
        raise HTTPException(status_code=404, detail="Chapter file not found")
    return JSONResponse({"ok": True, "filename": name, "content": content})


@router.put("/file")
async def editor_save(request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    payload = await request.json()
    item = find_book(state, str(payload.get("book") or ""))
    name = _filename(str(payload.get("filename") or ""))
    html = str(payload.get("html") or "")

    path = state.chapters.save_chapter_html_file(item.id, name, html)
    stored = state.chapters.get_chapters(item.id)
    changed = False
    for chapter in stored:
        if state.chapters._url_to_filename(chapter.url) == name and not chapter.fetched:
            chapter.fetched = True
            changed = True
    if changed:
        state.chapters.save_chapters(item.id, stored)
    item.recount(stored)
    generate_epub(item.id, stored, item, state.chapters)
    state.books.update_book(item)

    event = events.record(
        state,
        "success",
        "Chapter saved",
        f"{name} saved and the EPUB rebuilt.",
        page=f"/chapters?book={item.id}",
        details=[
            f"Saved {name} for {item.title or item.id}.",
            "The EPUB was rebuilt.",
        ],
    )
    return JSONResponse(
        {
            "ok": True,
            "filename": path.name,
            "book": book_json(state, item, include_chapters=True),
            "notification": event,
        }
    )


@router.post("/preview")
async def editor_preview(request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    payload = await request.json()
    item = find_book(state, str(payload.get("book") or ""))
    html = str(payload.get("html") or "")
    return JSONResponse({"ok": True, "html": sanitize(item.id, html)})


@router.post("/fetch")
async def editor_fetch(request: Request, user: str = Depends(require_login)):
    """Fetch a missing chapter file without leaving the editor."""
    state = get_state(request)
    payload = await request.json()
    item = find_book(state, str(payload.get("book") or ""))
    url = str(payload.get("url") or "")
    chapter = next((ch for ch in state.chapters.get_chapters(item.id) if ch.url == url), None)
    if chapter is None:
        raise HTTPException(status_code=404, detail="Chapter not found")
    try:
        html = await asyncio.to_thread(epub_fetch_chapter, url, item.id, url, state.chapters)
    except ScrapeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    if html is None:
        raise HTTPException(status_code=502, detail="Could not fetch chapter content")
    stored = state.chapters.get_chapters(item.id)
    for entry in stored:
        if entry.url == url:
            entry.fetched = True
    state.chapters.save_chapters(item.id, stored)
    item.recount(stored)
    generate_epub(item.id, stored, item, state.chapters)
    state.books.update_book(item)
    events.record(
        state,
        "success",
        "Chapter fetched",
        chapter.name or chapter.url,
        page=f"/chapters?book={item.id}",
        details=[f"Fetched {chapter.name or chapter.url} for {item.title or item.id} and rebuilt the EPUB."],
        notify=False,
    )
    return JSONResponse({"ok": True, "html": html})
