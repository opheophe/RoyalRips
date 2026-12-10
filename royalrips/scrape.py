"""Scraping Royal Road for book info, covers and chapter lists."""

import html
import re
from dataclasses import dataclass
from datetime import datetime
from html.parser import HTMLParser

from . import http
from .models import Chapter


class BookGone(Exception):
    """The Royal Road page no longer exists (HTTP 404/410)."""

    def __init__(self, url: str):
        super().__init__(url)
        self.url = url


class ScrapeError(Exception):
    """Royal Road answered in an unexpected way (e.g. a Cloudflare block)."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


@dataclass
class BookPage:
    """Everything the fetch pipeline needs from one book page request."""

    chapters: list[Chapter]
    info: dict


def _raise_if_gone(exc: http.HttpError, url: str) -> None:
    if exc.status in (404, 410):
        raise BookGone(url) from exc


def _http_error(exc: http.HttpError) -> ScrapeError:
    detail = getattr(exc, "detail", "")
    suffix = f" [{detail}]" if detail else ""
    if exc.status in (404, 410):
        return ScrapeError(f"Royal Road returned HTTP {exc.status}{suffix}", exc.status)
    if exc.status == 403:
        return ScrapeError(
            "Royal Road blocked the request (HTTP 403); this is usually Cloudflare bot protection "
            f"or rate limiting{suffix}",
            403,
        )
    if exc.status == 429:
        return ScrapeError(f"Royal Road is rate limiting requests (HTTP 429){suffix}", 429)
    return ScrapeError(f"Royal Road returned HTTP {exc.status}{suffix}", exc.status)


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
            if name == "author" or name == "twitter:creator" or prop in ("author", "books:author"):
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


def _empty_info() -> dict:
    return {"title": "", "author": "", "tags": [], "cover_url": "", "badge": ""}


def _get_page(url: str) -> str:
    try:
        return http.get(url).decode("utf-8", errors="replace")
    except BookGone:
        raise
    except http.HttpError as exc:
        _raise_if_gone(exc, url)
        raise _http_error(exc) from exc
    except Exception as exc:
        raise ScrapeError(f"Could not reach Royal Road: {exc}") from exc


def _parse_info(html_data: str) -> dict:
    result = _empty_info()
    parser = _PageParser()
    parser.feed(html_data)
    raw_title = parser.title
    raw_title = re.sub(r"\s*\|\s*Royal\s*Road.*$", "", raw_title, flags=re.IGNORECASE).strip()
    result["title"] = raw_title
    result["author"] = parser.author
    result["tags"] = parser.tags
    result["cover_url"] = parser.cover_url
    result["badge"] = parser.badge
    return result


def fetch_cover_image(url: str) -> bytes | None:
    if not url:
        return None
    try:
        return http.get(url)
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


def _parse_chapters(html_data: str) -> list[Chapter]:
    parser = _ChapterParser()
    parser.feed(html_data)
    return parser.chapters


def fetch_chapters(url: str) -> list[Chapter]:
    return _parse_chapters(_get_page(url))


def fetch_book_info(url: str) -> dict:
    if not url.strip():
        return _empty_info()
    return _parse_info(_get_page(url))


def fetch_book_page(url: str) -> BookPage:
    """Load a book page once and parse both its metadata and chapter list.

    The fiction page contains both, so calling :func:`fetch_chapters` and
    :func:`fetch_book_info` separately would send two identical requests in a
    row — exactly the burst Cloudflare answers with a 403.
    """
    if not url.strip():
        return BookPage([], _empty_info())
    html_data = _get_page(url)
    return BookPage(_parse_chapters(html_data), _parse_info(html_data))
