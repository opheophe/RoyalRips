"""HTML parser tests for the Royal Road scraper."""

import pytest

from royalrips import http
from royalrips.scrape import (
    BookGone,
    ScrapeError,
    _ChapterParser,
    _PageParser,
    fetch_book_info,
    fetch_book_page,
    fetch_chapters,
)


def test_page_parser_reads_metadata():
    html = """
    <html><head>
      <title>Example Story | Royal Road</title>
      <meta name="author" content="Author Name">
      <meta property="og:image" content="https://example.com/cover.jpg">
    </head><body>
      <a class="fiction-tag">Fantasy</a>
      <a class="fiction-tag">Adventure</a>
      <span class="bg-blue-hoki">Ongoing</span>
    </body></html>
    """
    parser = _PageParser()
    parser.feed(html)

    assert parser.title == "Example Story | Royal Road"
    assert parser.author == "Author Name"
    assert parser.tags == ["Fantasy", "Adventure"]
    assert parser.cover_url == "https://example.com/cover.jpg"
    assert parser.badge == "Ongoing"


def test_chapter_parser_reads_rows_and_unescapes_names():
    html = """
    <table><tbody>
      <tr class="chapter-row" data-url="/fiction/1/example/chapter/2/two">
        <td><a href="/fiction/1/example/chapter/2/two">Two &amp; More</a></td>
        <td><time unixtime="1700000000"></time></td>
      </tr>
    </tbody></table>
    """
    parser = _ChapterParser()
    parser.feed(html)

    assert len(parser.chapters) == 1
    chapter = parser.chapters[0]
    assert chapter.name == "Two & More"
    assert chapter.url == "https://www.royalroad.com/fiction/1/example/chapter/2/two"
    assert len(chapter.date) == 10


def _block(monkeypatch):
    def boom(url, timeout=20):
        raise http.HttpError(403, url)

    monkeypatch.setattr(http, "get", boom)


def test_fetch_book_info_raises_scrape_error_on_block(monkeypatch):
    _block(monkeypatch)
    with pytest.raises(ScrapeError):
        fetch_book_info("https://www.royalroad.com/fiction/1/example")


def test_fetch_chapters_raises_scrape_error_on_block(monkeypatch):
    _block(monkeypatch)
    with pytest.raises(ScrapeError):
        fetch_chapters("https://www.royalroad.com/fiction/1/example")


def test_fetch_book_info_raises_book_gone_on_404(monkeypatch):
    def gone(url, timeout=20):
        raise http.HttpError(404, url)

    monkeypatch.setattr(http, "get", gone)

    with pytest.raises(BookGone):
        fetch_book_info("https://www.royalroad.com/fiction/1/example")


def test_fetch_book_page_reads_info_and_chapters_with_one_request(monkeypatch):
    page_html = """
    <html><head>
      <title>Example Story | Royal Road</title>
      <meta name="author" content="Author Name">
    </head><body>
      <span class="bg-blue-hoki">Ongoing</span>
      <a class="fiction-tag">Fantasy</a>
      <table><tbody>
        <tr class="chapter-row" data-url="/fiction/1/example/chapter/2/two">
          <td><a href="/fiction/1/example/chapter/2/two">Two</a></td>
          <td><time unixtime="1700000000"></time></td>
        </tr>
      </tbody></table>
    </body></html>
    """
    calls = []

    def fake_get(url, timeout=20):
        calls.append(url)
        return page_html.encode("utf-8")

    monkeypatch.setattr(http, "get", fake_get)

    page = fetch_book_page("https://www.royalroad.com/fiction/1/example")

    assert calls == ["https://www.royalroad.com/fiction/1/example"]
    assert page.info["title"] == "Example Story"
    assert page.info["badge"] == "Ongoing"
    assert [c.name for c in page.chapters] == ["Two"]
