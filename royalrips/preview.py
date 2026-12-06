"""HTML to tagged plain text, used by the chapter preview pane."""

import html
from html.parser import HTMLParser


class PreviewFormatter(HTMLParser):
    """Collect ``(text, tags)`` segments with preview style tags."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.segments = []
        self._stack = []
        self._buf = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if self._skip:
            self._skip += 1
            return
        tag = tag.lower()
        if tag in ('script', 'style'):
            self._skip = 1
            return
        if tag in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
            self._stack.append(('heading', tag))
        elif tag in ('b', 'strong'):
            self._stack.append('bold')
        elif tag in ('i', 'em'):
            self._stack.append('italic')
        elif tag == 'u':
            self._stack.append('underline')
        elif tag == 'br':
            self._buf.append(('\n', set()))

    def handle_endtag(self, tag):
        if self._skip:
            self._skip -= 1
            return
        tag = tag.lower()
        if tag in ('p', 'div', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li', 'blockquote'):
            if self._buf:
                self._flush()
            self._buf.append(('\n\n', set()))
        if tag in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
            if self._stack and self._stack[-1] == ('heading', tag):
                self._stack.pop()
        elif tag in ('b', 'strong'):
            if self._stack and self._stack[-1] == 'bold':
                self._stack.pop()
        elif tag in ('i', 'em'):
            if self._stack and self._stack[-1] == 'italic':
                self._stack.pop()
        elif tag == 'u':
            if self._stack and self._stack[-1] == 'underline':
                self._stack.pop()

    def handle_data(self, data):
        if not self._skip and data.strip():
            tags = set()
            for item in self._stack:
                if item == 'bold':
                    tags.add('preview_bold')
                elif item == 'italic':
                    tags.add('preview_italic')
                elif item == 'underline':
                    tags.add('preview_underline')
                elif isinstance(item, tuple) and item[0] == 'heading':
                    tags.add(f'preview_{item[1]}')
            self._buf.append((data, tags))

    def handle_entityref(self, name):
        if not self._skip:
            character = html.unescape(f'&{name};')
            self._buf.append((character, set()))

    def _flush(self):
        if not self._buf:
            return
        text = ''.join(t for t, _ in self._buf).replace('\xa0', ' ')
        tags = set()
        for _, item_tags in self._buf:
            tags.update(item_tags)
        self.segments.append((text, tags))
        self._buf = []

    def get_result(self):
        if self._buf:
            self._flush()
        return self.segments


def format_preview(markup: str) -> list[tuple[str, set[str]]]:
    formatter = PreviewFormatter()
    formatter.feed(markup)
    return formatter.get_result()
