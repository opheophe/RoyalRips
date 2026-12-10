import pytest

from royalrips import http
from royalrips.fetch import FetchJob
from royalrips.models import Book, Chapter
from royalrips.scrape import BookGone, BookPage
from royalrips.storage import BooksManager, ChaptersManager


def chapter(name, url, fetched=False, hidden=False, date=""):
    return Chapter(name=name, date=date, url=url, fetched=fetched, hidden=hidden)


@pytest.fixture
def store(tmp_path):
    return BooksManager(root=tmp_path), ChaptersManager(root=tmp_path)


def make_job(store, **kwargs):
    books, chapters = store
    defaults = {
        "page_fetcher": lambda url: BookPage([], {}),
        "chapter_fetcher": lambda url, book_id, chapter_url, cm: None,
        "epub_writer": lambda *args: "fake.epub",
    }
    defaults.update(kwargs)
    return FetchJob(books, chapters, 0, **defaults)


def test_fetches_missing_chapters_and_regenerates_epub(store):
    books, chapters = store
    book = Book(url="u", id="b1", title="Book", author="Author")
    books.add_book(book)
    chapters.save_chapters("b1", [chapter("a", "u1", fetched=True), chapter("b", "u2")])

    def chapter_fetcher(url, book_id, chapter_url, cm):
        cm.save_chapter_html(book_id, chapter_url, "<p>x</p>")
        return "<p>x</p>"

    epubs = []
    job = make_job(
        store,
        page_fetcher=lambda url: BookPage(
            [chapter("a", "u1", fetched=True), chapter("b", "u2")],
            {"badge": "Ongoing", "tags": ["Fantasy"]},
        ),
        chapter_fetcher=chapter_fetcher,
        epub_writer=lambda *args: epubs.append(args) or "fake.epub",
    )

    result = job.run([book])

    assert result.chapters_fetched == 1
    assert result.chapters_failed == 0
    assert result.session_fetched == {"b1"}
    assert len(epubs) == 1

    stored = chapters.get_chapters("b1")
    assert all(c.fetched for c in stored)

    reloaded = books.get_book("b1")
    assert reloaded.chapters_fetched == 2
    assert reloaded.chapters_found == 2
    assert reloaded.badge == "Ongoing"
    assert reloaded.tags == ["Fantasy"]


def test_new_chapters_bump_counters_and_report_detail(store):
    books, chapters = store
    book = Book(url="u", id="b1", title="Book")
    books.add_book(book)
    chapters.save_chapters("b1", [chapter("a", "u1")])

    progress = []
    job = make_job(
        store,
        page_fetcher=lambda url: BookPage(
            [chapter("a", "u1"), chapter("b", "u2", date="2024-05-05")], {}
        ),
    )

    result = job.run([book], on_progress=progress.append)

    assert result.books_updated == 1
    assert len(chapters.get_chapters("b1")) == 2

    reloaded = books.get_book("b1")
    assert reloaded.chapters_found == 2
    assert reloaded.last_server_update == "2024-05-05"

    list_progress = [p for p in progress if p.phase == "list"]
    assert list_progress[0].detail == "1 new chapter(s) found"


def test_failed_chapter_is_counted_and_skips_epub(store):
    books, chapters = store
    book = Book(url="u", id="b1")
    books.add_book(book)
    chapters.save_chapters("b1", [chapter("a", "u1")])

    epubs = []
    job = make_job(
        store,
        chapter_fetcher=lambda *args: None,
        epub_writer=lambda *args: epubs.append(args) or "fake.epub",
    )

    result = job.run([book])

    assert result.chapters_failed == 1
    assert result.chapters_fetched == 0
    assert result.session_fetched == set()
    assert epubs == []


def test_cancel_mid_fetch_saves_what_was_fetched(store):
    books, chapters = store
    book = Book(url="u", id="b1")
    books.add_book(book)
    chapters.save_chapters("b1", [chapter("a", "u1"), chapter("b", "u2")])

    calls = {"n": 0}

    def chapter_fetcher(url, book_id, chapter_url, cm):
        cm.save_chapter_html(book_id, chapter_url, "<p>x</p>")
        calls["n"] += 1
        return "<p>x</p>"

    job = make_job(
        store,
        chapter_fetcher=chapter_fetcher,
        should_cancel=lambda: calls["n"] >= 1,
    )

    result = job.run([book])

    assert result.chapters_fetched == 1
    assert chapters.get_chapters("b1")[0].fetched is True
    assert books.get_book("b1").chapters_fetched == 1


def test_job_paces_requests_through_the_shared_gate(store, monkeypatch):
    books, chapters = store
    configured = []
    monkeypatch.setattr(http, "configure", lambda delay_ms: configured.append(delay_ms))

    FetchJob(books, chapters, 2500)

    assert configured == [2500]


def test_list_and_chapter_errors_keep_their_real_timestamp(store):
    books, chapters = store
    book = Book(url="u", id="b1")
    books.add_book(book)
    chapters.save_chapters("b1", [chapter("a", "u1")])

    def blocked(url):
        raise RuntimeError("blocked")

    def no_chapter(*args):
        raise RuntimeError("blocked")

    job = make_job(store, page_fetcher=blocked, chapter_fetcher=no_chapter)
    result = job.run([book])

    assert len(result.errors) == 2
    assert all(error.ts > 0 for error in result.errors)
    assert result.errors[0].book_id == "b1"


def test_epub_error_isolated_to_that_book(store):
    books, chapters = store
    book = Book(url="u", id="b1")
    books.add_book(book)
    chapters.save_chapters("b1", [chapter("a", "u1")])

    def epub_writer(*args):
        raise RuntimeError("boom")

    job = make_job(
        store,
        chapter_fetcher=lambda url, book_id, chapter_url, cm: "<p>x</p>",
        epub_writer=epub_writer,
    )

    result = job.run([book])

    assert result.chapters_fetched == 1
    assert any("EPUB error" in message for _, message in result.errors)
    assert books.get_book("b1").chapters_fetched == 1


def test_book_gone_sets_deleted_badge_and_inactive_status(store):
    books, chapters = store
    book = Book(url="u", id="b1", title="Book", status="Complete")
    books.add_book(book)

    def gone(url):
        raise BookGone(url)

    job = make_job(store, page_fetcher=gone)
    result = job.run([book])

    assert result.books_deleted == 1
    reloaded = books.get_book("b1")
    assert reloaded.badge == "Deleted"
    assert reloaded.status == "Inactive"


def test_deleted_badge_does_not_block_fetch(store):
    books, chapters = store
    book = Book(url="u", id="b1", title="Book", badge="Deleted", status="Active")
    books.add_book(book)
    chapters.save_chapters("b1", [chapter("a", "u1")])

    list_calls = []
    chapter_calls = []
    job = make_job(
        store,
        page_fetcher=lambda url: list_calls.append(url) or BookPage([], {}),
        chapter_fetcher=lambda url, book_id, chapter_url, cm: chapter_calls.append(chapter_url) or "<p>x</p>",
    )

    result = job.run([book])

    assert list_calls == ["u"]
    assert chapter_calls == ["u1"]
    assert result.chapters_fetched == 1


def test_empty_targets_is_a_no_op(store):
    job = make_job(store)
    result = job.run([])
    assert result.chapters_fetched == 0
    assert result.errors == []


def test_list_fetch_error_is_recorded(store):
    books, chapters = store
    book = Book(url="u", id="b1", title="Book")
    books.add_book(book)
    chapters.save_chapters("b1", [chapter("a", "u1")])

    def blocked(url):
        raise RuntimeError("Royal Road blocked the request (HTTP 403)")

    job = make_job(store, page_fetcher=blocked)
    result = job.run([book])

    assert result.errors
    assert any("chapter list" in message for _, message in result.errors)
    assert result.books_updated == 0


def test_unreadable_book_info_is_a_warning_not_an_error(store):
    books, chapters = store
    book = Book(url="u", id="b1", title="Book")
    books.add_book(book)
    chapters.save_chapters("b1", [chapter("a", "u1", fetched=True)])

    job = make_job(store, page_fetcher=lambda url: BookPage([], {}))
    result = job.run([book])

    assert result.errors == []
    assert len(result.warnings) == 1
    assert "left unchanged" in result.warnings[0][1]
