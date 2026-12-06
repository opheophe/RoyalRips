"""Import books from books/library.json and chapter files into Books/ structure,
then enrich with tags, badge, and cover image from RoyalRoad."""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from royalrips.models import Book, Chapter
from royalrips.scrape import fetch_book_info, fetch_cover_image
from royalrips.storage import BooksManager, ChaptersManager

LIBRARY_FILE = Path("books/library.json")
BOOKS_DIR = Path("books")

manager = BooksManager()
chapters_manager = ChaptersManager()


def import_library():
    if not LIBRARY_FILE.exists():
        print(f"Error: {LIBRARY_FILE} not found")
        return

    with open(LIBRARY_FILE, "r", encoding="utf-8") as f:
        library = json.load(f)

    imported = 0
    skipped = 0
    errors = []
    hidden_chapter_count = 0

    for entry in library:
        book_id = str(entry["id"])
        chapter_file = BOOKS_DIR / f"{book_id}.json"
        url = entry.get("url", "")

        if entry.get("complete", False):
            status = "Complete"
        else:
            status = "Active"

        chapters_fetched = 0
        chapters_hidden = 0
        chapters_data = []

        if chapter_file.exists():
            with open(chapter_file, "r", encoding="utf-8") as f:
                chapters_data = json.load(f)

        chapters = []
        for ch in chapters_data:
            hidden = ch.get("ignored", False)
            has_html = bool(ch.get("html"))

            book_chapter = Chapter(
                name=ch.get("title", ""),
                date="",
                url=ch.get("url", ""),
                hidden=hidden,
                fetched=has_html,
            )
            chapters.append(book_chapter)

            if hidden:
                chapters_hidden += 1
            if has_html and not hidden:
                chapters_fetched += 1

        chapters_found = sum(1 for ch in chapters if not ch.hidden)

        if chapters:
            chapters_manager.save_chapters(book_id, chapters)
            for ch in chapters_data:
                if ch.get("html"):
                    chapters_manager.save_chapter_html(book_id, ch["url"], ch["html"])

        existing = manager.get_book(book_id)
        if existing:
            existing.chapters_fetched = chapters_fetched
            existing.chapters_found = chapters_found
            existing.chapters_hidden = chapters_hidden
            existing.status = status
            manager.update_book(existing)
            skipped += 1
        else:
            book = Book(
                url=url,
                id=book_id,
                title=entry.get("name", ""),
                author=entry.get("author", ""),
                chapters_fetched=chapters_fetched,
                chapters_found=chapters_found,
                chapters_hidden=chapters_hidden,
                status=status,
            )
            manager.add_book(book)
            imported += 1

        hidden_chapter_count += chapters_hidden
        print(f"  {entry['name']}")
        print(f"    chapters: {chapters_found} found, {chapters_fetched} fetched, {chapters_hidden} hidden")

    total = len(library)
    print(f"\nDone. {imported} new books imported, {skipped} already existed out of {total} total.")
    if errors:
        print(f"Errors: {len(errors)}")
        for e in errors:
            print(f"  {e}")
    print(f"Total hidden chapters across all books: {hidden_chapter_count}")


def enrich_all():
    """Fetch tags, badge, and cover image from RoyalRoad for all books."""
    books = manager.all_books()
    print(f"\nEnriching {len(books)} books with data from RoyalRoad...\n")

    enriched = 0
    errors = []
    delay = 1.0

    for i, book in enumerate(books):
        if not book.url:
            continue

        print(f"  [{i+1}/{len(books)}] {book.title}", end="")

        try:
            info = fetch_book_info(book.url)

            changed = False
            if info.get("tags"):
                book.tags = info["tags"]
                changed = True
            if info.get("badge"):
                book.badge = info["badge"]
                changed = True
            if info.get("cover_url"):
                cover_data = fetch_cover_image(info["cover_url"])
                if cover_data:
                    manager.save_cover(book.id, cover_data)
                    book.has_cover = True
                    changed = True

            if changed:
                manager.update_book(book)
                enriched += 1
                print(f" -> badge={info.get('badge','')} tags={len(info.get('tags',[]))} cover={bool(book.has_cover)}")
            else:
                print(" -> no new data")

        except Exception as e:
            msg = f"{book.title}: {e}"
            errors.append(msg)
            print(f" -> ERROR: {e}")

        if i < len(books) - 1:
            time.sleep(delay)

    print(f"\nEnrichment done. {enriched}/{len(books)} books updated.")
    if errors:
        print(f"Errors ({len(errors)}):")
        for e in errors:
            print(f"  {e}")


if __name__ == "__main__":
    import_library()
    enrich_all()
