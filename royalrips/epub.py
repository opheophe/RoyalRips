import re
from urllib.request import urlopen, Request
from pathlib import Path

try:
    from ebooklib import epub
    HAS_EPUB = True
except ImportError:
    HAS_EPUB = False

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


def _extract_chapter_content(html: str) -> str | None:
    start_marker = '<div class="chapter-inner chapter-content"'
    start = html.find(start_marker)
    if start == -1:
        start = html.find('class="chapter-inner chapter-content"')
        if start == -1:
            return None
        tag_start = html.rfind("<", 0, start)
        if tag_start == -1:
            return None
        start = tag_start
    div_start = html.find(">", start)
    if div_start == -1:
        return None
    depth = 1
    i = div_start + 1
    while i < len(html) and depth > 0:
        if html[i] == "<":
            if html[i : i + 4] == "<!--":
                endc = html.find("-->", i + 4)
                if endc == -1:
                    endc = len(html)
                i = endc + 3
                continue
            if html[i : i + 6] == "</div>":
                depth -= 1
                if depth == 0:
                    return html[div_start + 1 : i]
                i += 6
            elif html[i : i + 5] == "<div " or html[i : i + 5] == "<div>" or html[i : i + 12] == "<div\n":
                depth += 1
                i += 1
            else:
                i += 1
        else:
            i += 1
    return None


def _download_images(html: str, book_id: str, chapters_manager) -> str:
    image_dir = chapters_manager.root / book_id / "images"
    image_dir.mkdir(parents=True, exist_ok=True)

    def _replace(m):
        tag = m.group(0)
        src_m = re.search(r'src="([^"]*)"', tag)
        if not src_m:
            return tag
        src = src_m.group(1)
        if not src or src.startswith("data:"):
            return tag
        try:
            req = Request(src, headers={"User-Agent": UA})
            with urlopen(req, timeout=10) as resp:
                data = resp.read()
            fname = src.split("/")[-1].split("?")[0]
            if not fname or "." not in fname:
                fname = f"img_{abs(hash(src))}.jpg"
            dest = image_dir / fname
            if not dest.exists():
                dest.write_bytes(data)
            local = f"images/{fname}"
            new_tag = tag[: src_m.start(1)] + local + tag[src_m.end(1) :]
            new_tag = re.sub(r'srcset="[^"]*"', "", new_tag)
            return new_tag
        except Exception:
            return tag

    return re.sub(r'<img[^>]+>', _replace, html)


def _strip_antipiracy(html: str) -> str:
    html = re.sub(r'<span[^>]*><br>[^<]*<br></span>', "", html)
    html = re.sub(r'\sclass="[^"]*"', "", html)
    return html


def fetch_chapter(url: str, book_id: str, chapter_url: str, chapters_manager) -> str | None:
    try:
        req = Request(url, headers={"User-Agent": UA})
        with urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        content = _extract_chapter_content(raw)
        if content is None:
            return None
        content = _strip_antipiracy(content)
        content = _download_images(content, book_id, chapters_manager)
        chapters_manager.save_chapter_html(book_id, chapter_url, content)
        return content
    except Exception:
        return None


def generate_epub(book_id: str, chapters: list, book, chapters_manager) -> Path | None:
    if not HAS_EPUB:
        return None
    try:
        b = epub.EpubBook()
        b.set_identifier(book.id)
        b.set_title(book.title)
        b.set_language("en")
        b.add_author(book.author)

        cover_path = chapters_manager.root / book_id / "cover.jpg"
        if cover_path.exists():
            with open(cover_path, "rb") as f:
                b.set_cover("cover.jpg", f.read())

        image_dir = chapters_manager.root / book_id / "images"
        image_map = {}
        if image_dir.exists():
            for img_path in sorted(image_dir.iterdir()):
                if img_path.suffix.lower() not in (".jpg", ".jpeg", ".png", ".gif", ".webp"):
                    continue
                ext = img_path.suffix.lower()
                mt = {
                    ".jpg": "image/jpeg",
                    ".jpeg": "image/jpeg",
                    ".png": "image/png",
                    ".gif": "image/gif",
                    ".webp": "image/webp",
                }.get(ext, "application/octet-stream")
                with open(img_path, "rb") as f:
                    img_data = f.read()
                img_item = epub.EpubImage()
                img_item.file_name = f"images/{img_path.name}"
                img_item.media_type = mt
                img_item.content = img_data
                b.add_item(img_item)
                image_map[img_path.name] = f"images/{img_path.name}"

        epub_chapters = []
        idx = 0
        for ch in chapters:
            if getattr(ch, "hidden", False):
                continue
            html_content = chapters_manager.load_chapter_html(book_id, ch.url)
            if html_content is None:
                continue
            full = (
                f'<?xml version="1.0" encoding="utf-8"?>\n'
                f'<!DOCTYPE html>\n'
                f'<html xmlns="http://www.w3.org/1999/xhtml">\n'
                f'<head><title>{ch.name}</title></head>\n'
                f'<body><h1>{ch.name}</h1>{html_content}</body></html>'
            )
            epub_ch = epub.EpubHtml(
                title=ch.name,
                file_name=f"chapter_{idx}.xhtml",
                lang="en",
            )
            epub_ch.content = full.encode("utf-8")
            b.add_item(epub_ch)
            epub_chapters.append(epub_ch)
            idx += 1

        if not epub_chapters:
            return None

        b.toc = epub_chapters
        b.add_item(epub.EpubNcx())
        b.spine = epub_chapters

        safe_author = re.sub(r'[\\/:*?"<>|]', "_", book.author)
        safe_title = re.sub(r'[\\/:*?"<>|]', "_", book.title)
        fname = f"{safe_author} - {safe_title}.epub"
        output = chapters_manager.root / book_id / fname
        epub.write_epub(str(output), b, {})
        return output
    except Exception:
        return None
