"""Books tab API: list, CRUD, clone, status, covers, EPUBs and fetch jobs."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from ..epub import generate_epub
from ..models import BADGES, NEXT_STATUS, STATUSES, Book, Chapter
from ..scrape import BookGone, ScrapeError, fetch_book_info, fetch_cover_image
from . import events
from .auth import require_login
from .deps import book_json, clean_tags, find_book, request_delay
from .state import get_state

router = APIRouter(prefix="/api", tags=["books"])


def _validate_url(url: str) -> str:
    value = str(url or "").strip()
    if not value.lower().startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Enter a full http(s) URL")
    return value


def _status(value: str, fallback: str = "Active") -> str:
    return value if value in STATUSES else fallback


def _badge(value: str) -> str:
    return value if value in BADGES else ""


@router.get("/books")
async def list_books(
    request: Request,
    search: str = "",
    status: str = "",
    badge: str = "",
    sort: str = "author",
    rev: bool = False,
    user: str = Depends(require_login),
):
    state = get_state(request)
    books = state.books.all_books()

    needle = search.strip().casefold()
    if needle:
        books = [
            b
            for b in books
            if needle in b.title.casefold()
            or needle in b.author.casefold()
            or any(needle in tag.casefold() for tag in b.tags)
        ]
    if status:
        books = [b for b in books if b.status == status]
    if badge:
        books = [b for b in books if b.badge == badge]

    if sort == "title":
        books.sort(key=lambda b: b.title.casefold(), reverse=rev)
    elif sort == "badge":
        books.sort(key=lambda b: b.badge.casefold(), reverse=rev)
    elif sort == "chapters":
        books.sort(
            key=lambda b: (b.chapters_fetched / max(b.chapters_found, 1)),
            reverse=rev,
        )
    elif sort == "updated":
        books.sort(key=lambda b: b.last_server_update or "", reverse=rev)
    else:
        books.sort(key=lambda b: b.author.casefold(), reverse=rev)

    return JSONResponse(
        {
            "ok": True,
            "books": [book_json(state, b) for b in books],
            "statuses": list(STATUSES),
            "badges": list(BADGES),
        }
    )


@router.get("/books/{book_id}")
async def get_book(book_id: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    book = find_book(state, book_id)
    return JSONResponse({"ok": True, "book": book_json(state, book, include_chapters=True)})


@router.post("/books")
async def add_book(request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    payload = await request.json()
    url = _validate_url(payload.get("url", ""))
    if state.books.get_book_by_url(url):
        raise HTTPException(status_code=409, detail="That book is already in the library")

    info: dict = {}
    warning = ""
    if payload.get("fetch_info", True):
        try:
            info = await asyncio.to_thread(fetch_book_info, url)
        except BookGone:
            raise HTTPException(status_code=404, detail="Royal Road returned 404 for that URL")
        except ScrapeError as exc:
            warning = f"Book added, but its badge/tags could not be refreshed: {exc}"
        except Exception as exc:
            warning = f"Book added, but its badge/tags could not be refreshed: {exc}"

    title = str(payload.get("title") or info.get("title") or "").strip()
    author = str(payload.get("author") or info.get("author") or "").strip()
    tags = clean_tags(payload.get("tags") or info.get("tags") or [])
    badge = _badge(str(payload.get("badge") or info.get("badge") or ""))
    book = Book(
        url=url,
        title=title,
        author=author,
        tags=tags,
        badge=badge,
        status=_status(str(payload.get("status") or "Active")),
    )

    cover_url = info.get("cover_url") or ""
    if cover_url:
        data = await asyncio.to_thread(fetch_cover_image, cover_url)
        if data:
            state.books.save_cover(book.id, data)
            book.has_cover = True

    state.books.add_book(book)
    events.record(
        state,
        "warning" if warning else "success",
        "Book added",
        title or url,
        page="/books",
        details=[
            f"Added {title or '(untitled)'} by {author or 'unknown author'} ({book.id}).",
            warning
            or (
                "Book information and cover fetched."
                if payload.get("fetch_info", True)
                else "No Royal Road lookup was requested."
            ),
        ],
        notify=False,
    )
    return JSONResponse(
        {"ok": True, "book": book_json(state, book), "warning": warning},
        status_code=201,
    )


@router.put("/books/{book_id}")
async def update_book(book_id: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    book = find_book(state, book_id)
    payload = await request.json()

    if "url" in payload:
        book.url = _validate_url(payload["url"])
    if "title" in payload:
        book.title = str(payload["title"]).strip()
    if "author" in payload:
        book.author = str(payload["author"]).strip()
    if "tags" in payload:
        book.tags = clean_tags(payload["tags"])
    if "status" in payload:
        book.status = _status(str(payload["status"]), book.status)
    if "badge" in payload:
        book.badge = _badge(str(payload["badge"]))

    state.books.update_book(book)
    changed = [name for name in ("url", "title", "author", "tags", "status", "badge") if name in payload]
    events.record(
        state,
        "success",
        "Book saved",
        book.title or book.id,
        page=f"/books?book={book.id}",
        details=[
            f"Saved {book.title or '(untitled)'} ({book.id}).",
            "Updated " + ", ".join(changed) + "." if changed else "No fields were changed.",
        ],
        notify=False,
    )
    return JSONResponse({"ok": True, "book": book_json(state, book)})


@router.delete("/books/{book_id}")
async def delete_book(book_id: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    book = find_book(state, book_id)
    stored = state.chapters.get_chapters(book.id)
    title = book.title or book.url
    state.books.delete_book(book_id, remove_files=True)
    event = events.record(
        state,
        "success",
        "Book deleted",
        title,
        page="/books",
        details=[
            f"Deleted {title} from the library ({book.id}).",
            f"Removed {len(stored)} chapter record(s) and the book folder "
            "(chapter files, images and EPUBs).",
        ],
    )
    return JSONResponse({"ok": True, "notification": event})


@router.post("/books/{book_id}/clone")
async def clone_book(book_id: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    src = find_book(state, book_id)
    dst = Book(
        url=src.url,
        title=src.title,
        author=src.author,
        tags=list(src.tags),
        status=src.status,
        badge=src.badge,
        has_cover=src.has_cover,
        chapters_fetched=src.chapters_fetched,
        chapters_found=src.chapters_found,
        chapters_hidden=src.chapters_hidden,
    )
    state.books.add_book(dst)

    stored = state.chapters.get_chapters(src.id)
    copies = [
        Chapter(
            name=ch.name,
            date=ch.date,
            url=ch.url,
            hidden=ch.hidden,
            fetched=ch.fetched,
            tag=ch.tag,
        )
        for ch in stored
    ]
    state.chapters.save_chapters(dst.id, copies)

    src_dir = state.books.book_dir(src.id)
    dst_dir = state.books.book_dir(dst.id)
    dst_dir.mkdir(parents=True, exist_ok=True)
    for name in ("chapters", "images"):
        source = src_dir / name
        if source.exists():
            shutil.copytree(source, dst_dir / name, dirs_exist_ok=True)
    cover = src_dir / "cover.jpg"
    if cover.exists():
        shutil.copy2(cover, dst_dir / "cover.jpg")

    events.record(
        state,
        "success",
        "Book cloned",
        dst.title or dst.id,
        page=f"/books?book={dst.id}",
        details=[
            f"Cloned {src.title or src.id} to {dst.title or dst.id} ({dst.id}).",
            f"Copied {len(copies)} chapter record(s) and the chapter, image and cover files.",
        ],
        notify=False,
    )
    return JSONResponse({"ok": True, "book": book_json(state, dst)}, status_code=201)


@router.post("/books/{book_id}/status")
async def cycle_status(book_id: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    book = find_book(state, book_id)
    payload = await request.json()
    requested = str(payload.get("status") or "")
    if requested in STATUSES:
        book.status = requested
    else:
        book.status = NEXT_STATUS.get(book.status, "Active")
    state.books.update_book(book)
    events.record(
        state,
        "success",
        "Status changed",
        f"{book.title or book.id} is now {book.status}.",
        page="/books",
        details=[f"{book.title or book.id} ({book.id}) is now {book.status}."],
        notify=False,
    )
    return JSONResponse({"ok": True, "book": book_json(state, book)})


@router.post("/books/{book_id}/refresh-info")
async def refresh_info(book_id: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    book = find_book(state, book_id)
    try:
        info = await asyncio.to_thread(fetch_book_info, book.url)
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
            {"ok": False, "deleted": True, "book": book_json(state, book), "notification": event},
            status_code=410,
        )
    except ScrapeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    if info.get("title"):
        book.title = info["title"]
    if info.get("author"):
        book.author = info["author"]
    if info.get("tags"):
        book.tags = clean_tags(info["tags"])
    if info.get("badge"):
        book.badge = _badge(info["badge"])
    if info.get("cover_url"):
        data = await asyncio.to_thread(fetch_cover_image, info["cover_url"])
        if data:
            state.books.save_cover(book.id, data)
            book.has_cover = True
    state.books.update_book(book)
    events.record(
        state,
        "success",
        "Book info updated",
        book.title or book.id,
        page=f"/books?book={book.id}",
        details=[f"Refreshed title, author, tags, badge and cover for {book.title or book.id}."],
        notify=False,
    )
    return JSONResponse({"ok": True, "book": book_json(state, book)})


@router.post("/books/fetch-info")
async def fetch_info_for_url(request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    payload = await request.json()
    url = _validate_url(payload.get("url", ""))
    try:
        info = await asyncio.to_thread(fetch_book_info, url)
    except BookGone:
        raise HTTPException(status_code=404, detail="Royal Road returned 404 for that URL")
    except ScrapeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    if not info.get("title") and not info.get("author"):
        raise HTTPException(status_code=502, detail="Could not read that Royal Road page")
    return JSONResponse({"ok": True, "info": info})


@router.get("/books/{book_id}/cover")
async def cover(book_id: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    book = find_book(state, book_id)
    path = state.books.book_dir(book.id) / "cover.jpg"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="No cover")
    with open(path, "rb") as handle:
        head = handle.read(16)
    return FileResponse(
        path,
        media_type=_image_media_type(head),
        headers={"Cache-Control": "no-store, max-age=0"},
    )


@router.post("/books/{book_id}/cover")
async def fetch_cover(book_id: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    book = find_book(state, book_id)
    try:
        info = await asyncio.to_thread(fetch_book_info, book.url)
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
            {"ok": False, "deleted": True, "book": book_json(state, book), "notification": event},
            status_code=410,
        )
    except ScrapeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    cover_url = info.get("cover_url") or ""
    if not cover_url:
        raise HTTPException(status_code=404, detail="Royal Road has no cover image for this book")
    data = await asyncio.to_thread(fetch_cover_image, cover_url)
    if not data:
        raise HTTPException(status_code=502, detail="Could not download the cover image")
    state.books.save_cover(book.id, data)
    book.has_cover = True
    state.books.update_book(book)
    stored = state.chapters.get_chapters(book.id)
    if stored:
        await asyncio.to_thread(generate_epub, book.id, stored, book, state.chapters)
    events.record(
        state,
        "success",
        "Cover saved",
        book.title or book.id,
        page=f"/books?book={book.id}",
        details=[
            f"Downloaded and saved the cover for {book.title or book.id}.",
            f"EPUB rebuilt from {len(stored)} chapter(s)." if stored else "No chapters to rebuild yet.",
        ],
        notify=False,
    )
    return JSONResponse({"ok": True, "book": book_json(state, book)})


def _looks_like_image(data: bytes) -> bool:
    return (
        data.startswith(b"\xff\xd8\xff")
        or data.startswith(b"\x89PNG\r\n\x1a\n")
        or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")
        or data[:6] in (b"GIF87a", b"GIF89a")
    )


def _image_media_type(data: bytes) -> str:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


@router.post("/books/{book_id}/cover/upload")
async def upload_cover(
    book_id: str,
    request: Request,
    user: str = Depends(require_login),
    file: UploadFile = File(...),
):
    state = get_state(request)
    book = find_book(state, book_id)
    data = await file.read()
    if not data or not _looks_like_image(data):
        raise HTTPException(status_code=400, detail="Choose a valid image file (JPEG, PNG, GIF or WebP)")
    state.books.save_cover(book.id, data)
    book.has_cover = True
    state.books.update_book(book)
    stored = state.chapters.get_chapters(book.id)
    if stored:
        await asyncio.to_thread(generate_epub, book.id, stored, book, state.chapters)
    events.record(
        state,
        "success",
        "Cover uploaded",
        book.title or book.id,
        page=f"/books?book={book.id}",
        details=[
            f"Uploaded a new cover for {book.title or book.id}.",
            f"EPUB rebuilt from {len(stored)} chapter(s)." if stored else "No chapters to rebuild yet.",
        ],
        notify=False,
    )
    return JSONResponse({"ok": True, "book": book_json(state, book)})


@router.get("/books/{book_id}/epub")
async def epub(book_id: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    book = find_book(state, book_id)
    folder = state.books.book_dir(book.id)
    candidates = sorted(folder.glob("*.epub"), key=lambda p: p.stat().st_mtime, reverse=True) if folder.exists() else []
    if not candidates:
        raise HTTPException(status_code=404, detail="No EPUB yet. Run Check and fetch first.")
    path = candidates[0]
    return FileResponse(path, filename=path.name, media_type="application/epub+zip")


@router.post("/books/{book_id}/epub")
async def rebuild_epub(book_id: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    book = find_book(state, book_id)
    stored = state.chapters.get_chapters(book.id)
    path = await asyncio.to_thread(generate_epub, book.id, stored, book, state.chapters)
    if path is None:
        raise HTTPException(status_code=400, detail="EPUB could not be generated")
    events.record(
        state,
        "success",
        "EPUB rebuilt",
        Path(path).name,
        page=f"/books?book={book.id}",
        details=[
            f"Rebuilt the EPUB for {book.title or book.id} from {len(stored)} chapter(s).",
            f"Saved {Path(path).name}.",
        ],
        notify=False,
    )
    return JSONResponse({"ok": True, "name": Path(path).name})


# -- fetch jobs --------------------------------------------------------------


@router.post("/fetch")
async def start_fetch(request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    payload = await request.json()
    book_ids = payload.get("book_ids") or []
    if book_ids:
        books = [state.books.get_book(str(book_id)) for book_id in book_ids]
        books = [book for book in books if book is not None]
    else:
        books = [book for book in state.books.all_books() if book.status == "Active"]
    if not books:
        raise HTTPException(status_code=400, detail="No books to check")
    try:
        job = state.jobs.start_fetch(books, request_delay(state, payload))
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return JSONResponse({"ok": True, "job": job.as_dict()}, status_code=202)


@router.get("/jobs")
async def list_jobs(request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    return JSONResponse({"ok": True, "jobs": state.jobs.list()})


@router.get("/jobs/{job_id}")
async def get_job(job_id: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    job = state.jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return JSONResponse({"ok": True, "job": job.as_dict()})


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(job_id: str, request: Request, user: str = Depends(require_login)):
    state = get_state(request)
    if not state.jobs.cancel(job_id):
        raise HTTPException(status_code=409, detail="Job is not running")
    events.record(
        state,
        "warning",
        "Job cancelled",
        job_id,
        page="/books",
        details=[f"Cancelled job {job_id}."],
        notify=False,
    )
    return JSONResponse({"ok": True})
