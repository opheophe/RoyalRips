from royalrips.models import Book, Chapter


def test_book_defaults():
    book = Book(url="https://example.com/fiction/1/x")
    assert book.title == ""
    assert book.status == "Active"
    assert book.chapters_fetched == 0
    assert book.chapters_found == 0
    assert book.chapters_hidden == 0
    assert book.id


def test_recount_counts_visible_fetched_and_hidden():
    book = Book(url="u")
    chapters = [
        Chapter(name="a", date="2024-01-01", url="1", fetched=True),
        Chapter(name="b", date="2024-01-02", url="2", fetched=False),
        Chapter(name="c", date="2024-01-03", url="3", fetched=True, hidden=True),
        Chapter(name="d", date="2024-01-04", url="4", fetched=False, hidden=True),
    ]

    book.recount(chapters)

    assert book.chapters_found == 2
    assert book.chapters_fetched == 1
    assert book.chapters_hidden == 2


def test_recount_hidden_only():
    book = Book(url="u")
    book.recount([Chapter(name="a", date="", url="1", fetched=True, hidden=True)])
    assert book.chapters_found == 0
    assert book.chapters_fetched == 0
    assert book.chapters_hidden == 1


def test_recount_empty_resets_counters():
    book = Book(url="u", chapters_fetched=9, chapters_found=9, chapters_hidden=9)
    book.recount([])
    assert (book.chapters_fetched, book.chapters_found, book.chapters_hidden) == (0, 0, 0)
