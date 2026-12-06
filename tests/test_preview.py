from royalrips.preview import PreviewFormatter, format_preview


def joined(markup):
    return "".join(text for text, _ in format_preview(markup))


def test_plain_text_passes_through():
    assert joined("<p>Hello world</p>") == "Hello world\n\n"


def test_bold_italic_underline_tags():
    tags_by_text = {
        text.strip(): tags
        for text, tags in format_preview("<p><b>bold</b></p><p><i>italic</i></p><p><u>under</u></p>")
        if text.strip()
    }
    assert "preview_bold" in tags_by_text["bold"]
    assert "preview_italic" in tags_by_text["italic"]
    assert "preview_underline" in tags_by_text["under"]


def test_headings_get_heading_tags():
    segments = format_preview("<h2>Title</h2>")
    text, tags = next((t, g) for t, g in segments if t.strip())
    assert text.strip() == "Title"
    assert "preview_h2" in tags


def test_script_and_style_content_is_skipped():
    result = joined("<p>keep</p><script>var x = 1;</script><style>.a{}</style>")
    assert "keep" in result
    assert "var x" not in result
    assert ".a{}" not in result


def test_br_becomes_newline():
    assert joined("<p>a<br>b</p>") == "a\nb\n\n"


def test_entity_reference_is_decoded():
    assert "&" in joined("<p>a &amp; b</p>")


def test_nbsp_is_normalised_to_space():
    assert "\xa0" not in joined("<p>a\xa0b</p>")


def test_formatter_class_is_reusable():
    formatter = PreviewFormatter()
    formatter.feed("<p>one</p>")
    assert any("one" in text for text, _ in formatter.get_result())


def test_empty_input():
    assert format_preview("") == []
