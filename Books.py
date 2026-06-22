import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.request import urlopen, Request
from pathlib import Path
import html
import os
import sys

if getattr(sys, 'frozen', False):
    _BOOKS_BASE = Path(os.path.dirname(sys.executable))
else:
    _BOOKS_BASE = Path(__file__).parent

BOOKS_DIR = _BOOKS_BASE / "Books"
BOOKS_FILE = BOOKS_DIR / "books.xml"


@dataclass
class Book:
    url: str
    title: str = ""
    author: str = ""
    chapters_fetched: int = 0
    chapters_found: int = 0
    chapters_hidden: int = 0
    tags: list[str] = field(default_factory=list)
    fetch_active: bool = True
    complete: bool = False
    has_cover: bool = False
    id: str = field(default_factory=lambda: datetime.now().strftime("%Y%m%d%H%M%S") + f"{datetime.now().microsecond // 1000:03d}")
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    modified_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    last_server_update: str = ""
    badge: str = ""

    @property
    def cover_path(self) -> Path:
        return BOOKS_DIR / self.id / "cover.jpg"


@dataclass
class Chapter:
    name: str
    date: str
    url: str
    hidden: bool = False
    fetched: bool = False
    tag: str = ""


class ChaptersManager:
    def _filepath(self, book_id: str) -> Path:
        return BOOKS_DIR / book_id / "chapters.xml"

    def _load_tree(self, book_id: str) -> ET.ElementTree:
        path = self._filepath(book_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            root = ET.Element("chapters")
            tree = ET.ElementTree(root)
            tree.write(path, encoding="utf-8", xml_declaration=True)
            return tree
        return ET.parse(path)

    def _save_tree(self, book_id: str, tree: ET.ElementTree):
        path = self._filepath(book_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        ET.indent(tree, space="  ")
        tree.write(path, encoding="utf-8", xml_declaration=True)

    def get_chapters(self, book_id: str) -> list[Chapter]:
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
        tree = self._load_tree(book_id)
        root = tree.getroot()
        for ch in root.findall("chapter"):
            if ch.get("url") in urls:
                if hidden:
                    ch.set("hidden", "true")
                else:
                    ch.set("hidden", "false")
        self._save_tree(book_id, tree)

    def clear_chapters(self, book_id: str):
        self.save_chapters(book_id, [])

    def chapter_html_dir(self, book_id: str) -> Path:
        return BOOKS_DIR / book_id / "chapters"

    def _url_to_filename(self, url: str) -> str:
        safe = url.replace("https://", "").replace("/", "_").replace("?", "_").replace("&", "_")
        return safe + ".html"

    def chapter_html_path(self, book_id: str, chapter_url: str) -> Path:
        return self.chapter_html_dir(book_id) / self._url_to_filename(chapter_url)

    def save_chapter_html(self, book_id: str, chapter_url: str, html: str):
        path = self.chapter_html_path(book_id, chapter_url)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(html, encoding="utf-8")

    def load_chapter_html(self, book_id: str, chapter_url: str) -> str | None:
        path = self.chapter_html_path(book_id, chapter_url)
        return path.read_text(encoding="utf-8") if path.exists() else None

    def image_dir(self, book_id: str) -> Path:
        return BOOKS_DIR / book_id / "images"

    def save_image(self, book_id: str, filename: str, data: bytes) -> Path:
        d = self.image_dir(book_id)
        d.mkdir(parents=True, exist_ok=True)
        dest = d / filename
        dest.write_bytes(data)
        return dest

    def merge_chapters(self, book_id: str, fetched: list[Chapter]) -> list[Chapter]:
        existing = self.get_chapters(book_id)
        existing_urls = {ch.url for ch in existing}
        merged = list(existing)
        for ch in fetched:
            if ch.url not in existing_urls:
                merged.append(ch)
        self.save_chapters(book_id, merged)
        return merged


class BooksManager:
    def __init__(self, filepath: Path = BOOKS_FILE):
        self.filepath = filepath
        self._ensure_file()

    def _ensure_file(self):
        BOOKS_DIR.mkdir(parents=True, exist_ok=True)
        if not self.filepath.exists():
            root = ET.Element("books")
            tree = ET.ElementTree(root)
            tree.write(self.filepath, encoding="utf-8", xml_declaration=True)

    def _load_tree(self) -> ET.ElementTree | None:
        try:
            return ET.parse(self.filepath)
        except Exception:
            return None

    def _save_tree(self, tree: ET.ElementTree):
        ET.indent(tree, space="  ")
        tree.write(self.filepath, encoding="utf-8", xml_declaration=True)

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
        ET.SubElement(e, "fetch_active").text = str(book.fetch_active).lower()
        ET.SubElement(e, "complete").text = str(book.complete).lower()
        ET.SubElement(e, "last_server_update").text = book.last_server_update
        ET.SubElement(e, "badge").text = book.badge
        return e

    def _element_to_book(self, e: ET.Element) -> Book:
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
            fetch_active=e.findtext("fetch_active", "true") == "true",
            complete=e.findtext("complete", "false") == "true",
            last_server_update=e.findtext("last_server_update", ""),
            badge=e.findtext("badge", ""),
        )

    def all_books(self) -> list[Book]:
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
        tree = self._load_tree()
        if tree is None:
            raise RuntimeError(f"Cannot add book: failed to read {self.filepath}")
        tree.getroot().append(self._book_to_element(book))
        self._save_tree(tree)

    def update_book(self, book: Book):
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
        tree = self._load_tree()
        if tree is None:
            return
        root = tree.getroot()
        for e in root.findall("book"):
            if e.findtext("id") == book_id:
                root.remove(e)
                break
        self._save_tree(tree)

    def save_cover(self, book_id: str, data: bytes):
        cover_dir = BOOKS_DIR / book_id
        cover_dir.mkdir(parents=True, exist_ok=True)
        (cover_dir / "cover.jpg").write_bytes(data)


class _PageParser(HTMLParser):
    _BADGE_LOOKUP = {v.lower(): v for v in ("Ongoing", "Completed", "Hiatus", "Inactive", "Dropped", "Stub")}

    def __init__(self):
        super().__init__()
        self.title = ""
        self.author = ""
        self.tags: list[str] = []
        self.cover_url = ""
        self.badge = ""
        self._in_title = False
        self._capturing_tag = False
        self._tag_buffer = ""
        self._in_badge_label = False
        self._badge_buffer = ""

    def handle_starttag(self, tag, attrs):
        attrs_dict = dict(attrs)
        if tag == "title":
            self._in_title = True
        if tag == "meta":
            name = attrs_dict.get("name", "").lower()
            prop = attrs_dict.get("property", "").lower()
            content = attrs_dict.get("content", "")
            if name == "author" or name == "twitter:creator" or prop == "author":
                self.author = content
            if prop == "og:image" or name == "twitter:image":
                if not self.cover_url:
                    self.cover_url = content
        if tag == "a":
            cls = attrs_dict.get("class", "")
            if "fiction-tag" in cls:
                self._capturing_tag = True
                self._tag_buffer = ""
        if tag == "span" and not self.badge:
            cls = attrs_dict.get("class", "")
            if "bg-blue-hoki" in cls:
                self._in_badge_label = True
                self._badge_buffer = ""

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag == "a" and self._capturing_tag:
            text = self._tag_buffer.strip()
            if text and text not in self.tags:
                self.tags.append(text)
            self._capturing_tag = False
            self._tag_buffer = ""
        if tag == "span" and self._in_badge_label:
            text = self._badge_buffer.strip()
            self.badge = self._BADGE_LOOKUP.get(text.lower(), "") or self.badge
            self._in_badge_label = False
            self._badge_buffer = ""

    def handle_data(self, data):
        if self._in_title:
            self.title = data.strip()
        if self._capturing_tag:
            self._tag_buffer += data.strip()
        if self._in_badge_label:
            self._badge_buffer += data.strip()


def fetch_book_info(url: str) -> dict:
    result = {"title": "", "author": "", "tags": [], "cover_url": "", "badge": ""}
    if not url.strip():
        return result
    try:
        req = Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"})
        with urlopen(req, timeout=10) as resp:
            html = resp.read().decode("utf-8", errors="replace")
        parser = _PageParser()
        parser.feed(html)
        raw_title = parser.title
        raw_title = re.sub(r"\s*\|\s*Royal\s*Road.*$", "", raw_title, flags=re.IGNORECASE).strip()
        result["title"] = raw_title
        result["author"] = parser.author
        result["tags"] = parser.tags
        result["cover_url"] = parser.cover_url
        result["badge"] = parser.badge
    except Exception:
        pass
    return result


def fetch_cover_image(url: str) -> bytes | None:
    if not url:
        return None
    try:
        req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(req, timeout=10) as resp:
            return resp.read()
    except Exception:
        return None


class _ChapterParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.chapters: list[Chapter] = []
        self._in_row = False
        self._td_idx = -1
        self._in_link = False
        self._buf = ""
        self._cur_name = ""
        self._cur_url = ""
        self._cur_date = ""

    def handle_starttag(self, tag, attrs):
        ad = dict(attrs)
        if tag == "tr" and "chapter-row" in (ad.get("class") or ""):
            self._in_row = True
            self._td_idx = -1
            self._buf = ""
            self._cur_url = ad.get("data-url", "")
            self._cur_date = ""
            return
        if not self._in_row:
            return
        if tag == "td":
            self._td_idx += 1
        if tag == "a" and self._td_idx == 0:
            self._in_link = True
            self._buf = ""
        if tag == "time" and self._td_idx == 1:
            ut = ad.get("unixtime")
            if ut:
                try:
                    self._cur_date = datetime.fromtimestamp(int(ut)).strftime("%Y-%m-%d")
                except (ValueError, OSError):
                    pass
            if not self._cur_date:
                dt = ad.get("datetime", "")
                if dt:
                    self._cur_date = dt[:10]

    def handle_endtag(self, tag):
        if not self._in_row:
            return
        if tag == "a" and self._in_link:
            self._in_link = False
        if tag == "tr":
            self._in_row = False
            name = html.unescape(self._buf.strip())
            if self._cur_url and name:
                self.chapters.append(Chapter(
                    name=name,
                    date=self._cur_date,
                    url="https://www.royalroad.com" + self._cur_url,
                ))

    def handle_data(self, data):
        if self._in_row and self._in_link:
            self._buf += data

    def handle_entityref(self, name):
        if self._in_row and self._in_link:
            self._buf += f"&{name};"

    def handle_charref(self, name):
        if self._in_row and self._in_link:
            self._buf += f"&#{name};"


def fetch_chapters(url: str) -> list[Chapter]:
    try:
        req = Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"})
        with urlopen(req, timeout=10) as resp:
            html_data = resp.read().decode("utf-8", errors="replace")
        parser = _ChapterParser()
        parser.feed(html_data)
        return parser.chapters
    except Exception:
        return []
