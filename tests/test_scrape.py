"""HTML parser tests for the Royal Road scraper."""

from royalrips.scrape import _ChapterParser, _PageParser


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
