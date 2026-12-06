"""Sanitize stored chapter HTML for the browser reader.

Chapter files come from Royal Road and may contain scripts, event handlers or
remote trackers. The editor still writes the raw file; only the reader route
passes content through this allowlist.
"""

from __future__ import annotations

import re

import bleach

ALLOWED_TAGS = [
    "a", "b", "blockquote", "br", "code", "div", "em", "h1", "h2", "h3", "h4",
    "h5", "h6", "hr", "i", "img", "li", "ol", "p", "pre", "span", "strong",
    "sub", "sup", "u", "ul",
]
ALLOWED_ATTRS = {
    "a": ["href", "title"],
    "img": ["src", "alt", "title"],
}


def sanitize(book_id: str, raw: str) -> str:
    raw = re.sub(r'srcset="[^"]*"', "", raw)
    raw = re.sub(
        r'''src=["']images/([^"']+)["']''',
        lambda m: f'src="/api/books/{book_id}/images/{m.group(1)}"',
        raw,
    )
    return bleach.clean(
        raw,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRS,
        protocols=["http", "https", "data"],
        strip=True,
    )
