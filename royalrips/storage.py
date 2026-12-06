"""Persistence for books and chapters (XML files under the books folder).

The web server handles requests on several threads at once (page loads, a
background fetch, scheduler jobs), so every public read/write takes a shared
re-entrant lock and XML files are replaced atomically. A torn ``books.xml`` is
the one failure mode that would lose the whole library, hence the extra care.
"""

import io
import os
import shutil
import threading
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

from . import paths
from .models import STATUSES, Book, Chapter

_DATA_LOCK = threading.RLock()


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _serialize_tree(tree: ET.ElementTree) -> bytes:
    ET.indent(tree, space="  ")
    buffer = io.BytesIO()
    tree.write(buffer, encoding="utf-8", xml_declaration=True)
    return buffer.getvalue()


def _safe_component(value: str) -> str:
    """Reject anything that could escape the data folder."""
    name = str(value or "").strip()
    if not name or name in (".", "..") or Path(name).name != name:
        raise ValueError("invalid identifier")
    return name


class ChaptersManager:
    def __init__(self, root: Path | None = None):
        self.root = Path(root) if root is not None else paths.BOOKS_DIR

    def book_dir(self, book_id: str) -> Path:
        return self.root / _safe_component(book_id)

    def _filepath(self, book_id: str) -> Path:
        return self.book_dir(book_id) / "chapters.xml"

    def _load_tree(self, book_id: str) -> ET.ElementTree:
        with _DATA_LOCK:
            path = self._filepath(book_id)
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists():
                root = ET.Element("chapters")
                tree = ET.ElementTree(root)
                _atomic_write_bytes(path, _serialize_tree(tree))
                return tree
            return ET.parse(path)

    def _save_tree(self, book_id: str, tree: ET.ElementTree):
        with _DATA_LOCK:
            path = self._filepath(book_id)
            path.parent.mkdir(parents=True, exist_ok=True)
            _atomic_write_bytes(path, _serialize_tree(tree))

    def get_chapters(self, book_id: str) -> list[Chapter]:
        with _DATA_LOCK:
            tree = self._load_tree(book_id)
            return [
                Chapter(
                    name=ch.get("name", ""),
                    date=ch.get("date", ""),
                    url=ch.get("url", ""),
                    hidden=ch.get("hidden", "false") == "true",
                    fetched=ch.get("fetched", "false") == "true",
                    tag=ch.get("tag", ""),
                )
                for ch in tree.getroot().findall("chapter")
            ]

    def save_chapters(self, book_id: str, chapters: list[Chapter]):
        with _DATA_LOCK:
            root = ET.Element("chapters")
            for ch in chapters:
                ch_elem = ET.SubElement(root, "chapter", name=ch.name, date=ch.date, url=ch.url)
                if ch.hidden:
                    ch_elem.set("hidden", "true")
                if ch.fetched:
                    ch_elem.set("fetched", "true")
                if ch.tag:
                    ch_elem.set("tag", ch.tag)
            tree = ET.ElementTree(root)
            self._save_tree(book_id, tree)

    def set_hidden(self, book_id: str, urls: list[str], hidden: bool = True):
        with _DATA_LOCK:
            tree = self._load_tree(book_id)
            root = tree.getroot()
            wanted = set(urls)
            for ch in root.findall("chapter"):
                if ch.get("url") in wanted:
                    ch.set("hidden", "true" if hidden else "false")
            self._save_tree(book_id, tree)

    def clear_chapters(self, book_id: str):
        self.save_chapters(book_id, [])

    def chapter_html_dir(self, book_id: str) -> Path:
        return self.book_dir(book_id) / "chapters"

    def _url_to_filename(self, url: str) -> str:
        safe = url.replace("https://", "").replace("/", "_").replace("?", "_").replace("&", "_")
        return safe + ".html"

    def chapter_html_path(self, book_id: str, chapter_url: str) -> Path:
        return self.chapter_html_dir(book_id) / self._url_to_filename(chapter_url)

    def list_chapter_html(self, book_id: str) -> list[Path]:
        with _DATA_LOCK:
            directory = self.chapter_html_dir(book_id)
            if not directory.exists():
                return []
            return sorted(p for p in directory.iterdir() if p.is_file() and p.suffix.lower() == ".html")

    def save_chapter_html(self, book_id: str, chapter_url: str, html: str):
        with _DATA_LOCK:
            path = self.chapter_html_path(book_id, chapter_url)
            _atomic_write_bytes(path, html.encode("utf-8"))

    def save_chapter_html_file(self, book_id: str, filename: str, html: str) -> Path:
        """Save by file name (the editor works with existing files)."""
        with _DATA_LOCK:
            path = self.chapter_html_dir(book_id) / _safe_component(filename)
            _atomic_write_bytes(path, html.encode("utf-8"))
            return path

    def load_chapter_html(self, book_id: str, chapter_url: str) -> str | None:
        with _DATA_LOCK:
            path = self.chapter_html_path(book_id, chapter_url)
            return path.read_text(encoding="utf-8") if path.exists() else None

    def load_chapter_html_file(self, book_id: str, filename: str) -> str | None:
        with _DATA_LOCK:
            path = self.chapter_html_dir(book_id) / _safe_component(filename)
            return path.read_text(encoding="utf-8") if path.exists() else None

    def delete_chapter_html(self, book_id: str, chapter_url: str) -> None:
        with _DATA_LOCK:
            self.chapter_html_path(book_id, chapter_url).unlink(missing_ok=True)

    def image_dir(self, book_id: str) -> Path:
        return self.book_dir(book_id) / "images"

    def save_image(self, book_id: str, filename: str, data: bytes) -> Path:
        with _DATA_LOCK:
            dest = self.image_dir(book_id) / _safe_component(filename)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            return dest

    def merge_chapters(self, book_id: str, fetched: list[Chapter]) -> list[Chapter]:
        with _DATA_LOCK:
            existing = self.get_chapters(book_id)
            by_url = {ch.url: ch for ch in existing}
            merged = list(existing)
            for ch in fetched:
                stored = by_url.get(ch.url)
                if stored is None:
                    merged.append(ch)
                elif not stored.date and ch.date:
                    # Backfill dates for chapters stored before date scraping existed.
                    stored.date = ch.date
            self.save_chapters(book_id, merged)
            return merged


class BooksManager:
    def __init__(self, filepath: Path | None = None, root: Path | None = None):
        self.root = Path(root) if root is not None else paths.BOOKS_DIR
        self.filepath = Path(filepath) if filepath is not None else self.root / "books.xml"
        self._ensure_file()

    def _ensure_file(self):
        with _DATA_LOCK:
            self.root.mkdir(parents=True, exist_ok=True)
            if not self.filepath.exists():
                root = ET.Element("books")
                tree = ET.ElementTree(root)
                _atomic_write_bytes(self.filepath, _serialize_tree(tree))

    def _load_tree(self) -> ET.ElementTree | None:
        with _DATA_LOCK:
            try:
                return ET.parse(self.filepath)
            except Exception:
                return None

    def _save_tree(self, tree: ET.ElementTree):
        with _DATA_LOCK:
            _atomic_write_bytes(self.filepath, _serialize_tree(tree))

    def _book_to_element(self, book: Book) -> ET.Element:
        e = ET.Element("book")
        ET.SubElement(e, "url").text = book.url
        ET.SubElement(e, "id").text = book.id
        ET.SubElement(e, "title").text = book.title
        ET.SubElement(e, "author").text = book.author
        ET.SubElement(e, "chapters_fetched").text = str(book.chapters_fetched)
        ET.SubElement(e, "chapters_found").text = str(book.chapters_found)
        ET.SubElement(e, "chapters_hidden").text = str(book.chapters_hidden)
        ET.SubElement(e, "tags").text = ", ".join(book.tags)
        ET.SubElement(e, "has_cover").text = str(book.has_cover).lower()
        ET.SubElement(e, "status").text = book.status
        ET.SubElement(e, "last_server_update").text = book.last_server_update
        ET.SubElement(e, "badge").text = book.badge
        return e

    def _element_to_book(self, e: ET.Element) -> Book:
        status = e.findtext("status", "Active")
        if status not in STATUSES:
            status = "Active"
        return Book(
            url=e.findtext("url", ""),
            id=e.findtext("id", ""),
            title=e.findtext("title", ""),
            author=e.findtext("author", ""),
            chapters_fetched=int(e.findtext("chapters_fetched", "0")),
            chapters_found=int(e.findtext("chapters_found", "0")),
            chapters_hidden=int(e.findtext("chapters_hidden", "0")),
            tags=[t.strip() for t in e.findtext("tags", "").split(",") if t.strip()],
            has_cover=e.findtext("has_cover", "false") == "true",
            status=status,
            last_server_update=e.findtext("last_server_update", ""),
            badge=e.findtext("badge", ""),
        )

    def all_books(self) -> list[Book]:
        with _DATA_LOCK:
            tree = self._load_tree()
            if tree is None:
                return []
            return [self._element_to_book(e) for e in tree.getroot().findall("book")]

    def get_book(self, book_id: str) -> Book | None:
        for book in self.all_books():
            if book.id == book_id:
                return book
        return None

    def get_book_by_url(self, url: str) -> Book | None:
        for book in self.all_books():
            if book.url == url:
                return book
        return None

    def add_book(self, book: Book):
        with _DATA_LOCK:
            tree = self._load_tree()
            if tree is None:
                raise RuntimeError(f"Cannot add book: failed to read {self.filepath}")
            tree.getroot().append(self._book_to_element(book))
            self._save_tree(tree)

    def update_book(self, book: Book):
        with _DATA_LOCK:
            tree = self._load_tree()
            if tree is None:
                raise RuntimeError(f"Cannot update book: failed to read {self.filepath}")
            root = tree.getroot()
            for e in root.findall("book"):
                if e.findtext("id") == book.id:
                    root.remove(e)
                    break
            root.append(self._book_to_element(book))
            self._save_tree(tree)

    def remove_book(self, book_id: str):
        with _DATA_LOCK:
            tree = self._load_tree()
            if tree is None:
                return
            root = tree.getroot()
            for e in root.findall("book"):
                if e.findtext("id") == book_id:
                    root.remove(e)
                    break
            self._save_tree(tree)

    def book_dir(self, book_id: str) -> Path:
        return self.root / _safe_component(book_id)

    def delete_book(self, book_id: str, *, remove_files: bool = True):
        """Remove a book from the library and, optionally, its folder."""
        with _DATA_LOCK:
            self.remove_book(book_id)
            if remove_files:
                shutil.rmtree(self.book_dir(book_id), ignore_errors=True)

    def save_cover(self, book_id: str, data: bytes):
        with _DATA_LOCK:
            cover_dir = self.book_dir(book_id)
            cover_dir.mkdir(parents=True, exist_ok=True)
            _atomic_write_bytes(cover_dir / "cover.jpg", data)
