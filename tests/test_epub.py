import zipfile

import pytest

from royalrips.epub import HAS_EPUB, generate_epub, _extract_chapter_content, _strip_antipiracy
from royalrips.models import Book, Chapter
from royalrips.storage import ChaptersManager

pytestmark = pytest.mark.skipif(not HAS_EPUB, reason="ebooklib is not installed")


def make_book(**kwargs):
    fields = {"url": "https://example.com/fiction/1/x", "title": "Title", "author": "Author"}
    fields.update(kwargs)
    return Book(**fields)


def test_extract_chapter_content_returns_inner_div():
    html = '<html><div class="chapter-inner chapter-content"><p>text</p><div>nested</div></div></html>'
    assert _extract_chapter_content(html) == "<p>text</p><div>nested</div>"


def test_extract_includes_author_notes_around_content():
    note = (
        '<div class="portlet solid author-note-portlet">'
        '<div class="portlet-title"><div class="caption">'
        '<span class="caption-subject bold uppercase">A note from Author</span>'
        '</div></div>'
        '<div class="portlet-body author-note">{body}</div></div>'
    )
    html = note.format(body="<p>before</p>") + \
        '<div class="chapter-inner chapter-content"><p>body</p></div>' + \
        note.format(body="<p>after</p>")
    content = _extract_chapter_content(html)
    assert '<p><strong>A note from Author</strong></p><p>before</p>' in content
    assert '<p>body</p>' in content
    assert '<p><strong>A note from Author</strong></p><p>after</p>' in content
    assert content.index("before") < content.index("body") < content.index("after")


def test_extract_returns_none_without_marker():
    assert _extract_chapter_content("<html><body>nothing</body></html>") is None


def test_strip_antipiracy_removes_spans_and_classes():
    html = '<p class="x"><span><br>ad<br></span>keep</p>'
    cleaned = _strip_antipiracy(html)
    assert "class=" not in cleaned
    assert "ad" not in cleaned
    assert "keep" in cleaned


def test_generate_epub_returns_none_without_stored_chapters(tmp_path):
    chapters = ChaptersManager(root=tmp_path)
    assert generate_epub("b1", [Chapter(name="a", date="", url="u1")], make_book(), chapters) is None


def test_generate_epub_skips_hidden_and_unstored(tmp_path):
    chapters = ChaptersManager(root=tmp_path)
    stored = [
        Chapter(name="Visible", date="", url="u1"),
        Chapter(name="Hidden", date="", url="u2", hidden=True),
        Chapter(name="Not fetched", date="", url="u3"),
    ]
    chapters.save_chapter_html("b1", "u1", "<p>visible</p>")
    chapters.save_chapter_html("b1", "u2", "<p>hidden</p>")

    output = generate_epub("b1", stored, make_book(), chapters)

    assert output is not None and output.exists()
    with zipfile.ZipFile(output) as zf:
        names = zf.namelist()
    assert "mimetype" in names
    chapter_files = [n for n in names if "chapter_" in n]
    assert len(chapter_files) == 1


def test_generate_epub_sanitises_filename(tmp_path):
    chapters = ChaptersManager(root=tmp_path)
    chapters.save_chapter_html("b1", "u1", "<p>text</p>")

    output = generate_epub("b1", [Chapter(name="a", date="", url="u1")],
                           make_book(author="A/B", title="C:D"), chapters)

    assert output is not None
    assert output.name == "A_B - C_D.epub"


def test_generate_epub_includes_cover(tmp_path):
    chapters = ChaptersManager(root=tmp_path)
    chapters.save_chapter_html("b1", "u1", "<p>text</p>")
    (tmp_path / "b1").mkdir(parents=True, exist_ok=True)
    (tmp_path / "b1" / "cover.jpg").write_bytes(b"fakejpg")

    output = generate_epub("b1", [Chapter(name="a", date="", url="u1")], make_book(), chapters)

    assert output is not None
    with zipfile.ZipFile(output) as zf:
        assert any(n.endswith("cover.jpg") for n in zf.namelist())
