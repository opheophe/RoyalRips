import xml.etree.ElementTree as ET

import pytest

from royalrips.models import Book, Chapter
from royalrips.storage import ChaptersManager, BooksManager


@pytest.fixture
def root(tmp_path):
    return tmp_path / "Books"


@pytest.fixture
def books(root):
    return BooksManager(root=root)


@pytest.fixture
def chapters(root):
    return ChaptersManager(root=root)


def make_book(url="https://example.com/fiction/1/x", **kwargs):
    return Book(url=url, **kwargs)


# --- BooksManager ---------------------------------------------------------


def test_creates_books_file_under_root(root, books):
    assert books.filepath == root / "books.xml"
    assert books.filepath.exists()
    assert ET.parse(books.filepath).getroot().tag == "books"


def test_add_get_update_remove(books):
    book = make_book(title="A", author="Someone")
    books.add_book(book)

    assert [b.id for b in books.all_books()] == [book.id]
    loaded = books.get_book(book.id)
    assert loaded is not None
    assert loaded.title == "A"

    loaded.title = "B"
    books.update_book(loaded)

    assert len(books.all_books()) == 1
    assert books.get_book(book.id).title == "B"

    books.remove_book(book.id)
    assert books.all_books() == []


def test_update_replaces_without_duplicating(books):
    first = make_book(url="u1", title="one", id="b1")
    second = make_book(url="u2", title="two", id="b2")
    books.add_book(first)
    books.add_book(second)

    first.title = "one-edited"
    books.update_book(first)

    stored = books.all_books()
    assert len(stored) == 2
    assert {b.id for b in stored} == {first.id, second.id}
    assert books.get_book(first.id).title == "one-edited"


def test_tags_roundtrip(books):
    books.add_book(make_book(tags=["Time Loop", "Comedy"]))
    loaded = books.all_books()[0]
    assert loaded.tags == ["Time Loop", "Comedy"]


def test_unknown_status_falls_back_to_active(books):
    books.add_book(make_book(status="Nonsense"))
    assert books.all_books()[0].status == "Active"


def test_get_book_by_url(books):
    book = make_book(url="https://example.com/fiction/42/x")
    books.add_book(book)
    assert books.get_book_by_url("https://example.com/fiction/42/x").id == book.id
    assert books.get_book_by_url("https://example.com/missing") is None


def test_save_cover_uses_root(root, books):
    books.save_cover("b1", b"\xff\xd8data")
    assert (root / "b1" / "cover.jpg").read_bytes() == b"\xff\xd8data"


# --- ChaptersManager ------------------------------------------------------


def test_chapters_roundtrip(chapters):
    stored = [
        Chapter(name="Chapter 1", date="2024-01-01", url="u1", fetched=True),
        Chapter(name="Chapter 2", date="2024-01-02", url="u2", hidden=True, tag="fav"),
    ]
    chapters.save_chapters("b1", stored)

    loaded = chapters.get_chapters("b1")

    assert [(c.name, c.date, c.url, c.fetched, c.hidden, c.tag) for c in loaded] == [
        ("Chapter 1", "2024-01-01", "u1", True, False, ""),
        ("Chapter 2", "2024-01-02", "u2", False, True, "fav"),
    ]


def test_merge_appends_only_new_urls(chapters):
    chapters.save_chapters("b1", [Chapter(name="a", date="", url="u1")])

    merged = chapters.merge_chapters(
        "b1",
        [Chapter(name="a again", date="2024-01-01", url="u1"),
         Chapter(name="b", date="2024-01-02", url="u2")],
    )

    assert [c.url for c in merged] == ["u1", "u2"]
    assert merged[0].name == "a"
    assert chapters.get_chapters("b1") == merged


def test_merge_is_idempotent(chapters):
    chapters.save_chapters("b1", [Chapter(name="a", date="2024-01-01", url="u1")])
    chapters.merge_chapters("b1", [Chapter(name="a", date="2024-01-01", url="u1")])
    assert len(chapters.get_chapters("b1")) == 1


def test_merge_backfills_missing_dates_only(chapters):
    chapters.save_chapters(
        "b1",
        [Chapter(name="a", date="", url="u1"), Chapter(name="b", date="2023-05-05", url="u2")],
    )

    merged = chapters.merge_chapters(
        "b1",
        [Chapter(name="a", date="2024-06-06", url="u1"),
         Chapter(name="b", date="2024-06-07", url="u2")],
    )

    assert merged[0].date == "2024-06-06"
    assert merged[1].date == "2023-05-05"


def test_set_hidden_by_url(chapters):
    chapters.save_chapters(
        "b1",
        [Chapter(name="a", date="", url="u1"), Chapter(name="b", date="", url="u2")],
    )

    chapters.set_hidden("b1", ["u1"])

    assert chapters.get_chapters("b1")[0].hidden is True
    assert chapters.get_chapters("b1")[1].hidden is False

    chapters.set_hidden("b1", ["u1"], hidden=False)
    assert chapters.get_chapters("b1")[0].hidden is False


def test_chapter_html_roundtrip_and_path_sanitising(root, chapters):
    chapters.save_chapter_html("b1", "https://site/chapter/1?a=1&b=2", "<p>hi</p>")

    assert chapters.load_chapter_html("b1", "https://site/chapter/1?a=1&b=2") == "<p>hi</p>"
    saved = list((root / "b1" / "chapters").iterdir())
    assert len(saved) == 1
    assert "/" not in saved[0].name

    assert chapters.load_chapter_html("b1", "https://site/missing") is None


def test_save_image_under_root(root, chapters):
    dest = chapters.save_image("b1", "pic.jpg", b"data")
    assert dest == root / "b1" / "images" / "pic.jpg"
    assert dest.read_bytes() == b"data"
