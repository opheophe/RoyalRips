import os
import re
import sys
import subprocess
import webbrowser
import configparser
import html
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from pathlib import Path
from datetime import datetime, timezone
import time
import shutil
import difflib
import winsound
import threading
import zipfile
from html.parser import HTMLParser
from Books import BooksManager, Book, Chapter, fetch_book_info, fetch_cover_image, fetch_chapters, ChaptersManager, BOOKS_DIR
from Epub import fetch_chapter as epub_fetch_chapter, generate_epub, _strip_antipiracy as normalize_html

if getattr(sys, 'frozen', False):
    BASE_DIR = Path(sys._MEIPASS)
    PROGRAM_DIR = Path(os.path.dirname(sys.executable))
else:
    BASE_DIR = Path(__file__).parent
    PROGRAM_DIR = BASE_DIR

manager = BooksManager()
chapters_manager = ChaptersManager()
EDITOR_PATH = BASE_DIR / "Editor.py"

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

SETTINGS_FILE = PROGRAM_DIR / "Settings.ini"
EDITOR_SETTINGS_FILE = PROGRAM_DIR / "Editor.ini"
LOGS_DIR = PROGRAM_DIR / "logs"
LOG_KEEP = 10

def _exception_logger(exc_type, exc_value, exc_tb):
    import traceback
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    log_path = LOGS_DIR / f"crash_{now.strftime('%Y-%m-%d %H%M%S')}.txt"
    try:
        with open(log_path, "w", encoding="utf-8") as f:
            traceback.print_exception(exc_type, exc_value, exc_tb, file=f)
    except Exception:
        pass
    old = sorted(LOGS_DIR.glob("crash_*.txt"), key=lambda p: p.stat().st_mtime, reverse=True)
    for p in old[LOG_KEEP:]:
        try:
            p.unlink()
        except Exception:
            pass
    sys.__excepthook__(exc_type, exc_value, exc_tb)

sys.excepthook = _exception_logger

def log_operation(msg):
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    log_path = LOGS_DIR / f"Operations {now.strftime('%Y-%m-%d')}.log"
    try:
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"{now.strftime('%H:%M:%S')} - {msg}\n")
    except Exception:
        pass

def load_settings():
    config = configparser.ConfigParser()
    config.read_dict({"Window": {"width": "1500", "height": "560", "split": "500", "split_preview": "500", "preview_width": "1000", "preview_zoom": "0", "table_font_size": "9", "delay": "2000", "see_hidden": "true", "fetch_on_start": "false", "show_preview": "true"},
                      "Backup": {"active": "true", "days_between": "5", "keep": "3"}})
    if SETTINGS_FILE.exists():
        config.read(SETTINGS_FILE)
    return config

def save_settings(config):
    with open(SETTINGS_FILE, "w") as f:
        config.write(f)

settings = load_settings()
see_hidden = settings["Window"].get("see_hidden", "true") == "true"
show_preview = settings["Window"].get("show_preview", "true") == "true"
fetch_on_start = settings["Window"].get("fetch_on_start", "false") == "true"
fetch_delay = int(settings["Window"].get("delay", "2000"))
preview_width = int(settings["Window"].get("preview_width", "1000"))
preview_zoom = int(settings["Window"].get("preview_zoom", "0"))
table_font_size = int(settings["Window"].get("table_font_size", "9"))
backup_active = settings.get("Backup", "active", fallback="true") == "true"
backup_days = int(settings.get("Backup", "days_between", fallback="5"))
backup_keep = int(settings.get("Backup", "keep", fallback="3"))
BACKUP_DIR = PROGRAM_DIR / "Backups"
nobackup = False
_backup_thread = None
_backup_after_id = None
_backup_state = None
cancel_flag = False
session_fetched_books = set()
get_list_times = []
fetch_times = []
menu_chapter_tree = None
_sort_col = "author"
_sort_rev = False
STATUS_ICON_HEIGHT = 12
_STATUS_IMAGES = None

def _get_status_images():
    global _STATUS_IMAGES
    if _STATUS_IMAGES is not None:
        return _STATUS_IMAGES
    base = BASE_DIR
    names = ["Complete", "Active", "Inactive", "Incomplete", "Fetched", "Hidden"]
    imgs = {}
    for name in names:
        p = base / "resources" / f"Image_{name}.png"
        if p.exists():
            img = Image.open(p)
            w = int(round(img.width * STATUS_ICON_HEIGHT / img.height))
            imgs[name] = img.resize((w, STATUS_ICON_HEIGHT), Image.LANCZOS)
        else:
            imgs[name] = Image.new("RGBA", (STATUS_ICON_HEIGHT, STATUS_ICON_HEIGHT), (128, 128, 128, 255))
    _STATUS_IMAGES = imgs
    return imgs

def _stitch_status(book):
    imgs = _get_status_images()
    key = book.status if book.status in imgs else "Active"
    parts = [imgs[key]]
    if book.chapters_found == 0 or book.chapters_found > book.chapters_fetched:
        parts.append(imgs["Incomplete"])
    w = sum(img.width for img in parts)
    h = max(img.height for img in parts)
    dst = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    x = 0
    for img in parts:
        dst.paste(img, (x, 0), img)
        x += img.width
    return dst


def _stitch_chapter_status(chapter):
    imgs = _get_status_images()
    if chapter.hidden:
        key = "Hidden"
    elif chapter.fetched:
        key = "Fetched"
    else:
        key = "Incomplete"
    return imgs[key].copy()


def open_add_book(*, edit_book: Book | None = None):
    is_edit = edit_book is not None

    win = tk.Toplevel(root)
    win.title("Edit Book" if is_edit else "Add Book")
    win.resizable(False, False)
    win.transient(root)
    win.grab_set()
    win.update_idletasks()
    r_x, r_y, r_w, r_h = root.winfo_x(), root.winfo_y(), root.winfo_width(), root.winfo_height()
    w_w, w_h = win.winfo_reqwidth(), win.winfo_reqheight()
    win.geometry(f"+{r_x + (r_w - w_w)//2}+{r_y + (r_h - w_h)//2}")

    frame = ttk.Frame(win, padding=8)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(1, weight=1)

    cover_data = {"path": None, "raw_bytes": None}
    _fetched_badge = [edit_book.badge if is_edit else ""]

    if is_edit and edit_book.has_cover and edit_book.cover_path.exists():
        cover_data["raw_bytes"] = edit_book.cover_path.read_bytes()

    cover_frame = ttk.Frame(frame, width=120, height=160, relief="solid", borderwidth=1)
    cover_frame.grid(row=0, column=0, rowspan=99, padx=(0, 8), pady=(0, 4), sticky="n")
    cover_frame.pack_propagate(False)

    cover_label = ttk.Label(cover_frame, text="No Cover", anchor="center")
    cover_label.pack(fill="both", expand=True)

    def set_cover_from_file():
        path = filedialog.askopenfilename(
            parent=win,
            title="Select Cover Image",
            filetypes=[("Image files", "*.jpg *.jpeg *.png *.gif *.bmp"), ("All files", "*.*")]
        )
        if not path:
            return
        cover_data["raw_bytes"] = Path(path).read_bytes()
        cover_data["path"] = path
        _display_cover(cover_data["raw_bytes"])

    def _display_cover(data: bytes):
        if not HAS_PIL:
            cover_label.config(text="Cover loaded\n(PIL needed\nfor preview)")
            return
        from io import BytesIO
        try:
            img = Image.open(BytesIO(data))
            img.thumbnail((116, 156))
            photo = ImageTk.PhotoImage(img)
            cover_label.config(image=photo, text="")
            cover_label.image = photo
        except Exception:
            cover_label.config(text="Invalid\nimage")

    if cover_data["raw_bytes"]:
        _display_cover(cover_data["raw_bytes"])

    cover_label.bind("<Button-1>", lambda e: set_cover_from_file())

    url_var = tk.StringVar(value=edit_book.url if is_edit else "")
    title_var = tk.StringVar(value=edit_book.title if is_edit else "")
    author_var = tk.StringVar(value=edit_book.author if is_edit else "")
    tags_var = tk.StringVar(value=", ".join(edit_book.tags) if is_edit else "")
    status_var = tk.StringVar(value=edit_book.status if is_edit else "Active")
    badge_var = tk.StringVar(value=edit_book.badge if is_edit else "")
    feedback_var = tk.StringVar()

    ttk.Label(frame, text="URL:").grid(row=0, column=1, sticky="w")
    url_entry = ttk.Entry(frame, textvariable=url_var, width=60)
    url_entry.grid(row=0, column=2, padx=(4, 0), sticky="ew")
    url_entry.focus()

    ttk.Label(frame, text="Title:").grid(row=1, column=1, sticky="w")
    title_entry = ttk.Entry(frame, textvariable=title_var, width=60)
    title_entry.grid(row=1, column=2, padx=(4, 0), sticky="ew")

    ttk.Label(frame, text="Author:").grid(row=2, column=1, sticky="w")
    author_entry = ttk.Entry(frame, textvariable=author_var, width=60)
    author_entry.grid(row=2, column=2, padx=(4, 0), sticky="ew")

    ttk.Label(frame, text="Badge:").grid(row=3, column=1, sticky="w")
    badge_entry = ttk.Entry(frame, textvariable=badge_var, width=60, state="readonly")
    badge_entry.grid(row=3, column=2, padx=(4, 0), sticky="ew")

    ttk.Label(frame, text="Tags:").grid(row=4, column=1, sticky="w")
    tags_entry = ttk.Entry(frame, textvariable=tags_var, width=60, state="readonly")
    tags_entry.grid(row=4, column=2, padx=(4, 0), sticky="ew")

    feedback_label = ttk.Label(frame, textvariable=feedback_var, foreground="gray")
    feedback_label.grid(row=5, column=2, sticky="w")

    ttk.Label(frame, text="Status:").grid(row=6, column=1, sticky="w")
    status_combo = ttk.Combobox(frame, textvariable=status_var, values=["Active", "Complete", "Inactive"], state="readonly", width=15)
    status_combo.grid(row=6, column=2, padx=(4, 0), sticky="w")

    frame.columnconfigure(2, weight=1)

    def do_fetch():
        url = url_var.get().strip()
        if not url:
            return
        feedback_var.set("Fetching...")
        root.update_idletasks()
        info = fetch_book_info(url)
        if info["title"]:
            title_var.set(info["title"])
        if info["author"]:
            author_var.set(info["author"])
        if info["tags"]:
            tags_var.set(", ".join(info["tags"]))
        if info["badge"]:
            _fetched_badge[0] = info["badge"]
            badge_var.set(info["badge"])
        if info["cover_url"]:
            data = fetch_cover_image(info["cover_url"])
            if data:
                cover_data["raw_bytes"] = data
                _display_cover(data)
        if info["title"] or info["author"] or info["tags"]:
            feedback_var.set("Fetched successfully")
        else:
            feedback_var.set("Could not auto-fetch \u2013 enter manually")

    def on_url_change(*_):
        if not is_edit and url_var.get().strip():
            root.after(600, do_fetch)

    url_var.trace_add("write", on_url_change)

    def save():
        url = url_var.get().strip()
        title = title_var.get().strip()
        author = author_var.get().strip()
        tags = [t.strip() for t in tags_var.get().split(",") if t.strip()]
        if not url:
            messagebox.showwarning("Missing URL", "URL is required.", parent=win)
            return
        try:
            if is_edit:
                book = Book(url=url, title=title, author=author, tags=tags,
                            has_cover=cover_data["raw_bytes"] is not None,
                            chapters_fetched=edit_book.chapters_fetched,
                            chapters_found=edit_book.chapters_found,
                            status=status_var.get(),
                            id=edit_book.id, created_at=edit_book.created_at,
                            badge=_fetched_badge[0])
                manager.update_book(book)
            else:
                book = Book(url=url, title=title, author=author, tags=tags,
                            has_cover=cover_data["raw_bytes"] is not None,
                            status=status_var.get(),
                            badge=_fetched_badge[0])
                manager.add_book(book)
            if cover_data["raw_bytes"]:
                manager.save_cover(book.id, cover_data["raw_bytes"])
            win.destroy()
            refresh_book_list()
        except Exception as e:
            messagebox.showerror("Error", f"Could not save book:\n{e}", parent=win)

    btn_frame = ttk.Frame(frame)
    btn_frame.grid(row=7, column=1, columnspan=2, pady=(6, 0))
    ttk.Button(btn_frame, text="Save", command=save).pack(side="left", padx=4)
    if is_edit:
        ttk.Button(btn_frame, text="Refetch", command=do_fetch).pack(side="left", padx=4)
    ttk.Button(btn_frame, text="Cancel", command=win.destroy).pack(side="left", padx=4)


def refresh_book_list():
    selected = book_tree.selection()
    try:
        books = manager.all_books()
    except Exception as e:
        with open("debug.log", "a") as f:
            f.write(f"all_books error: {e}\n")
        books = []
    for item in book_tree.get_children():
        book_tree.delete(item)
    if not hasattr(book_tree, '_status_photos'):
        book_tree._status_photos = {}
    else:
        book_tree._status_photos.clear()
    col = _sort_col
    rev = _sort_rev
    try:
        if col == "author":
            books = sorted(books, key=lambda b: b.author.lower(), reverse=rev)
        elif col == "title":
            books = sorted(books, key=lambda b: b.title.lower(), reverse=rev)
        elif col == "chapters":
            def ch_key(b):
                try:
                    return b.chapters_fetched / max(b.chapters_found, 1)
                except ZeroDivisionError:
                    return 0
            books = sorted(books, key=ch_key, reverse=rev)
        elif col == "badge":
            books = sorted(books, key=lambda b: b.badge, reverse=rev)
    except Exception as e:
        with open("debug.log", "a") as f:
            f.write(f"sort error: {e}\n")
    for book in books:
        chapters = f"{book.chapters_fetched} / {book.chapters_found}"
        if book.chapters_hidden:
            chapters += f" ({book.chapters_hidden})"
        badge_val = book.badge or ""
        tags = []
        if book.id in session_fetched_books:
            tags.append("session_fetched")
        stitched = _stitch_status(book)
        if stitched:
            photo = ImageTk.PhotoImage(stitched)
            book_tree._status_photos[book.id] = photo
            img_kw = {"image": photo}
        else:
            img_kw = {}
        book_tree.insert("", "end", iid=book.id,
                         values=(book.author, book.title, badge_val, chapters),
                         tags=tuple(tags) if tags else (),
                         **img_kw)
    for item_id in selected:
        if book_tree.exists(item_id):
            book_tree.selection_add(item_id)
    if not book_tree.selection() and books:
        first = book_tree.get_children()[0]
        book_tree.selection_set(first)
        book_tree.focus(first)
        book_tree.see(first)


def _update_last_server_update(book):
    stored = chapters_manager.get_chapters(book.id)
    dates = [ch.date for ch in stored if ch.date]
    book.last_server_update = max(dates) if dates else ""


def _format_eta(seconds: float) -> str:
    if seconds < 60:
        return f"{int(seconds)}s"
    m = int(seconds // 60)
    s = int(seconds % 60)
    return f"{m}m {s}s"


def _open_epub_or_error(book):
    safe_author = re.sub(r'[\\/:*?"<>|]', "_", book.author)
    safe_title = re.sub(r'[\\/:*?"<>|]', "_", book.title)
    epub_path = BOOKS_DIR / book.id / f"{safe_author} - {safe_title}.epub"
    if epub_path.exists():
        os.startfile(epub_path)
    else:
        messagebox.showerror("Error", "No epub file found. Run Check & Fetch first.", parent=root)


def _update_book_row(book):
    if not book_tree.exists(book.id):
        return
    bch = f"{book.chapters_fetched} / {book.chapters_found}"
    if book.chapters_hidden:
        bch += f" ({book.chapters_hidden})"
    badge_val = book.badge or ""
    tags = []
    if book.id in session_fetched_books:
        tags.append("session_fetched")
    if not hasattr(book_tree, '_status_photos'):
        book_tree._status_photos = {}
    kw = {"values": (book.author, book.title, badge_val, bch), "tags": tuple(tags) if tags else ()}
    stitched = _stitch_status(book)
    if stitched:
        photo = ImageTk.PhotoImage(stitched)
        book_tree._status_photos[book.id] = photo
        kw["image"] = photo
    else:
        book_tree._status_photos.pop(book.id, None)
        kw["image"] = ""
    book_tree.item(book.id, **kw)


def check_and_fetch(btn):
    global cancel_flag, session_fetched_books, get_list_times, fetch_times
    btn.configure(state="disabled")
    cancel_flag = False
    abort_btn["state"] = "normal"
    progress_bar.pack(side="left", fill="x", expand=True)
    eta_label.pack(side="left", padx=(8, 0))
    try:
        books = [b for b in manager.all_books() if b.status == "Active"]
        if not books:
            progress_bar.pack_forget()
            eta_label.pack_forget()
            abort_btn["state"] = "disabled"
            btn.configure(state="normal")
            return
        # Phase 1: get list for all books
        progress_bar["maximum"] = len(books)
        progress_var.set(0)
        eta_label.configure(text="")
        root.update_idletasks()
        for i, book in enumerate(books):
            if cancel_flag:
                break
            t0 = time.time()
            stored_before = chapters_manager.get_chapters(book.id)
            count_before = len(stored_before)
            chapters = fetch_chapters(book.url)
            elapsed = time.time() - t0
            get_list_times.append(elapsed)
            if chapters:
                chapters_manager.merge_chapters(book.id, chapters)
            stored = chapters_manager.get_chapters(book.id)
            if len(stored) > count_before:
                book.chapters_hidden = sum(1 for ch in stored if ch.hidden)
                book.chapters_fetched = sum(1 for ch in stored if ch.fetched and not ch.hidden)
                book.chapters_found = sum(1 for ch in stored if not ch.hidden)
                book.modified_at = datetime.now(timezone.utc).isoformat()
                try:
                    manager.update_book(book)
                except RuntimeError as e:
                    with open("debug.log", "a") as f:
                        f.write(f"check_and_fetch phase1 update_book error: {e}\n")
                _update_book_row(book)
            _update_last_server_update(book)
            info = fetch_book_info(book.url)
            if info.get("badge"):
                book.badge = info["badge"]
            if info.get("tags"):
                book.tags = info["tags"]
            manager.update_book(book)
            _update_book_row(book)
            progress_var.set(i + 1)
            remaining = len(books) - (i + 1)
            avg = sum(get_list_times) / len(get_list_times) if get_list_times else 0
            eta = remaining * (avg + fetch_delay / 1000)
            eta_label.configure(text=_format_eta(eta))
            root.update_idletasks()
            if i < len(books) - 1 and not cancel_flag:
                root.update()
                time.sleep(fetch_delay / 1000)
        if cancel_flag:
            refresh_book_list()
            progress_bar.pack_forget()
            eta_label.pack_forget()
            abort_btn["state"] = "disabled"
            btn.configure(state="normal")
            return
        # Phase 2: collect and fetch all unfetched chapters
        all_to_fetch = []
        book_chapters = {}
        for book in books:
            stored = chapters_manager.get_chapters(book.id)
            book_chapters[book.id] = stored
            for ch in stored:
                if not ch.fetched:
                    all_to_fetch.append((book, ch))
        if not all_to_fetch:
            progress_bar.pack_forget()
            eta_label.pack_forget()
            abort_btn["state"] = "disabled"
            btn.configure(state="normal")
            return
        progress_bar["maximum"] = len(all_to_fetch)
        progress_var.set(0)
        eta_label.configure(text="")
        root.update_idletasks()
        books_with_fetches = set()
        for idx, (book, ch) in enumerate(all_to_fetch):
            if cancel_flag:
                break
            t0 = time.time()
            result = epub_fetch_chapter(ch.url, book.id, ch.url, chapters_manager)
            elapsed = time.time() - t0
            fetch_times.append(elapsed)
            if result is not None:
                stored = book_chapters[book.id]
                for si, sc in enumerate(stored):
                    if sc.url == ch.url:
                        stored[si].fetched = True
                        break
                book.chapters_fetched = sum(1 for c in stored if c.fetched and not c.hidden)
                book.chapters_found = sum(1 for c in stored if not c.hidden)
                book.chapters_hidden = sum(1 for c in stored if c.hidden)
                books_with_fetches.add(book.id)
                session_fetched_books.add(book.id)
                _update_book_row(book)
            progress_var.set(idx + 1)
            remaining = len(all_to_fetch) - (idx + 1)
            avg = sum(fetch_times) / len(fetch_times) if fetch_times else 0
            eta = remaining * (avg + fetch_delay / 1000)
            eta_label.configure(text=_format_eta(eta))
            root.update_idletasks()
            if idx < len(all_to_fetch) - 1 and not cancel_flag:
                root.update()
                time.sleep(fetch_delay / 1000)
        # save and update only books that had fetches
        for book in books:
            if book.id not in books_with_fetches:
                continue
            stored = book_chapters[book.id]
            chapters_manager.save_chapters(book.id, stored)
            generate_epub(book.id, stored, book, chapters_manager)
            book.chapters_fetched = sum(1 for ch in stored if ch.fetched and not ch.hidden)
            book.chapters_found = sum(1 for ch in stored if not ch.hidden)
            book.chapters_hidden = sum(1 for ch in stored if ch.hidden)
            book.modified_at = datetime.now(timezone.utc).isoformat()
            try:
                manager.update_book(book)
            except RuntimeError as e:
                with open("debug.log", "a") as f:
                    f.write(f"check_and_fetch update_book error: {e}\n")
            session_fetched_books.add(book.id)
            _update_book_row(book)
        refresh_book_list()
    except Exception as e:
        with open("debug.log", "a") as f:
            f.write(f"check_and_fetch error: {e}\n")
    progress_bar.pack_forget()
    eta_label.pack_forget()
    abort_btn["state"] = "disabled"
    btn.configure(state="normal")
    wav = BASE_DIR / "resources" / "success_longer.wav"
    if wav.exists():
        winsound.PlaySound(str(wav), winsound.SND_ASYNC)


def show_update_dialog(book_id: str, ch, list_idx: int, old_html: str, new_html: str,
                       stored: list, chapter_url: str):
    old_lines = old_html.splitlines(keepends=True)
    new_lines = new_html.splitlines(keepends=True)
    diff = list(difflib.ndiff(old_lines, new_lines))
    has_diff = any(l[0] in ("-", "+") for l in diff)
    if not has_diff:
        return

    win = tk.Toplevel(root)
    win.title(f"Update: {ch.name}")
    win.transient(root)
    win.grab_set()
    win.geometry("800x500")
    r_x, r_y, r_w, r_h = root.winfo_x(), root.winfo_y(), root.winfo_width(), root.winfo_height()
    win.geometry(f"+{r_x + (r_w - 800)//2}+{r_y + (r_h - 500)//2}")

    paned = ttk.PanedWindow(win, orient="horizontal")
    paned.pack(fill="both", expand=True, padx=4, pady=4)

    left_frame = ttk.Frame(paned)
    right_frame = ttk.Frame(paned)
    paned.tk.call(paned._w, "add", left_frame._w, "-weight", 1)
    paned.tk.call(paned._w, "add", right_frame._w, "-weight", 1)

    ttk.Label(left_frame, text="Current", font=("", 9, "bold")).pack(anchor="w")
    left_text = tk.Text(left_frame, wrap="none", font=("Courier", 8))
    left_text.pack(fill="both", expand=True)
    left_scroll = ttk.Scrollbar(left_frame, orient="vertical", command=left_text.yview)
    left_scroll.pack(side="right", fill="y")
    left_text.configure(yscrollcommand=left_scroll.set)

    ttk.Label(right_frame, text="New", font=("", 9, "bold")).pack(anchor="w")
    right_text = tk.Text(right_frame, wrap="none", font=("Courier", 8))
    right_text.pack(fill="both", expand=True)
    right_scroll = ttk.Scrollbar(right_frame, orient="vertical", command=right_text.yview)
    right_scroll.pack(side="right", fill="y")
    right_text.configure(yscrollcommand=right_scroll.set)

    def sync_scroll(*args):
        left_text.yview_moveto(args[0])
        right_text.yview_moveto(args[0])
    left_text.configure(yscrollcommand=lambda *a: (right_text.yview_moveto(a[0]), sync_scroll(*a)))
    right_text.configure(yscrollcommand=lambda *a: (left_text.yview_moveto(a[0]), sync_scroll(*a)))

    result = {"approved": False}

    for line in diff:
        tag_left = None
        tag_right = None
        marker = line[0]
        content = line[2:]
        if marker == "-":
            tag_left = "removed"
            tag_right = None
        elif marker == "+":
            tag_left = None
            tag_right = "added"
        else:
            pass  # unchanged
        if tag_left:
            left_text.insert("end", content, tag_left)
        elif marker != "+":
            left_text.insert("end", content)
        if tag_right:
            right_text.insert("end", content, tag_right)
        elif marker != "-":
            right_text.insert("end", content)

    left_text.tag_config("removed", background="#fdd")
    right_text.tag_config("added", background="#dfd")
    left_text.configure(state="disabled")
    right_text.configure(state="disabled")

    btn_frame = ttk.Frame(win)
    btn_frame.pack(pady=4)
    def approve():
        result["approved"] = True
        win.destroy()
    def decline():
        win.destroy()
    ttk.Button(btn_frame, text="Approve", command=approve).pack(side="left", padx=4)
    ttk.Button(btn_frame, text="Decline", command=decline).pack(side="left", padx=4)

    root.wait_window(win)

    if result["approved"]:
        chapters_manager.save_chapter_html(book_id, chapter_url, new_html)
        stored[list_idx].fetched = True


def show_book_detail(book: Book | None):
    for w in detail_inner.winfo_children():
        w.destroy()

    if not book:
        label = ttk.Label(detail_inner, text="Select a book", anchor="center", foreground="gray")
        label.pack(expand=True)
        return

    detail_inner.columnconfigure(0, weight=0)
    detail_inner.columnconfigure(1, weight=1)
    detail_inner.rowconfigure(0, weight=0)
    detail_inner.rowconfigure(1, weight=0)
    detail_inner.rowconfigure(2, weight=0)
    detail_inner.rowconfigure(3, weight=1)

    cover_img = None

    if HAS_PIL and book.has_cover:
        cover_path = book.cover_path
        if cover_path.exists():
            try:
                img = Image.open(cover_path)
                img.thumbnail((140, 200))
                cover_img = ImageTk.PhotoImage(img)
                cover_label = ttk.Label(detail_inner, image=cover_img)
                cover_label.image = cover_img
                cover_label.grid(row=0, column=0, padx=(0, 10), pady=4, sticky="n")
            except Exception:
                pass

    TAG_COLORS = ["#e0f7fa", "#fce4ec", "#e8f5e9", "#fff3e0", "#f3e5f5", "#e1f5fe", "#f1f8e9", "#fbe9e7"]

    info_frame = ttk.Frame(detail_inner)
    info_frame.grid(row=0, column=1, sticky="nw", pady=4)

    def set_wraplength(w):
        for lbl in wrap_labels[:]:
            try:
                lbl.configure(wraplength=max(w - 10, 100))
            except tk.TclError:
                wrap_labels.remove(lbl)

    wrap_labels = []

    title_frame = ttk.Frame(info_frame)
    title_frame.pack(anchor="w")
    title_lbl = ttk.Label(title_frame, text=book.title, font=("", 11, "bold"))
    title_lbl.pack(side="left")
    wrap_labels.append(title_lbl)
    link_lbl = tk.Label(title_frame, text="\U0001f517", fg="blue", cursor="hand2", font=("", 11))
    link_lbl.pack(side="left", padx=(4, 0))
    link_lbl.bind("<Button-1>", lambda e, u=book.url: webbrowser.open(u))

    author_lbl = ttk.Label(info_frame, text=f"by {book.author}")
    author_lbl.pack(anchor="w", pady=(0, 4))
    wrap_labels.append(author_lbl)

    if book.badge:
        import random as _random
        STATUS_COLORS = {
            "Completed": "#4caf50", "Ongoing": "#2196f3", "Hiatus": "#ff9800",
            "Inactive": "#f44336", "Dropped": "#b71c1c", "Stub": "#9e9e9e",
        }
        _random.seed(book.badge)
        sc = STATUS_COLORS.get(book.badge, f"#{_random.randint(0, 0xffffff):06x}")
        _random.seed()
        status_badge = tk.Label(info_frame, text=f" {book.badge} ", bg=sc, fg="white",
                                font=("", 9, "bold"), padx=6, pady=1)
        status_badge.pack(anchor="w", pady=(0, 4))

    if book.tags:
        bg = ttk.Style().lookup("TFrame", "background") or "#f0f0f0"
        tag_text = tk.Text(info_frame, wrap="word", borderwidth=0, highlightthickness=0,
                           bg=bg, font=("", 9), height=max(1, len(book.tags) // 4))
        tag_text.pack(anchor="w", fill="x", pady=(0, 4))
        for i, tag in enumerate(book.tags):
            if i > 0:
                tag_text.insert("end", "  ")
            color = TAG_COLORS[i % len(TAG_COLORS)]
            tag_text.insert("end", tag)
            end_idx = tag_text.index("end-1c")
            start_idx = tag_text.index(f"{end_idx} - {len(tag)}c")
            tag_text.tag_add(f"t{i}", start_idx, end_idx)
            tag_text.tag_config(f"t{i}", background=color, font=("", 9))
        tag_text.configure(state="disabled")

    hidden_info = f" ({book.chapters_hidden} hidden)" if book.chapters_hidden else ""
    chapters_lbl = ttk.Label(info_frame, text=f"Chapters: {book.chapters_fetched} / {book.chapters_found}{hidden_info}")
    chapters_lbl.pack(anchor="w")
    wrap_labels.append(chapters_lbl)

    if book.last_server_update:
        latest_lbl = ttk.Label(info_frame, text=f"Latest: {book.last_server_update}")
        latest_lbl.pack(anchor="w")
        wrap_labels.append(latest_lbl)

    if HAS_PIL:
        stitched = _stitch_status(book)
        if stitched:
            photo = ImageTk.PhotoImage(stitched)
            if not hasattr(detail_inner, '_status_photos'):
                detail_inner._status_photos = []
            detail_inner._status_photos.append(photo)
            row = ttk.Frame(info_frame)
            row.pack(anchor="w")
            ttk.Label(row, image=photo).pack(side="left")
            ttk.Label(row, text=f"Status: {book.status}", font=("", 9)).pack(side="left", padx=(3, 0))
            wrap_labels.append(row)

    root.after(10, lambda: set_wraplength(detail_inner.winfo_width() - 160))
    detail_inner.bind("<Configure>", lambda e: set_wraplength(e.width - 160), add="+")

    if not cover_img:
        placeholder = ttk.Label(detail_inner, text="No Cover", anchor="center", relief="solid", borderwidth=1, width=20)
        placeholder.grid(row=0, column=0, padx=(0, 10), pady=4, sticky="n")

    sep = ttk.Separator(detail_inner, orient="horizontal")
    sep.grid(row=1, column=0, columnspan=2, sticky="ew", pady=8)

    header_frame = ttk.Frame(detail_inner)
    header_frame.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 2))

    btn_frame = ttk.Frame(header_frame)
    btn_frame.pack(side="right")

    def do_get_list():
        chapters = fetch_chapters(book.url)
        if not chapters:
            return
        chapters_manager.merge_chapters(book.id, chapters)
        stored = chapters_manager.get_chapters(book.id)
        book.chapters_hidden = sum(1 for ch in stored if ch.hidden)
        book.chapters_fetched = sum(1 for ch in stored if ch.fetched and not ch.hidden)
        book.chapters_found = sum(1 for ch in stored if not ch.hidden)
        _update_last_server_update(book)
        book.modified_at = datetime.now(timezone.utc).isoformat()
        try:
            manager.update_book(book)
        except RuntimeError as e:
            with open("debug.log", "a") as f:
                f.write(f"do_get_list update_book error: {e}\n")
            messagebox.showerror("Error", f"Failed to save book data:\n{e}")
            return
        refresh_chapter_tree()
        _update_book_row(book)

    def refresh_chapter_tree():
        for item in chapter_tree.get_children():
            chapter_tree.delete(item)
        chapter_tree._status_photos.clear()
        stored = chapters_manager.get_chapters(book.id)
        for i, ch in enumerate(stored):
            if not see_hidden and ch.hidden:
                continue
            if ch.hidden:
                tags = ("hidden",)
            elif ch.fetched:
                tags = ("fetched",)
            else:
                tags = ("unfetched",)
            stitched = _stitch_chapter_status(ch)
            photo = ImageTk.PhotoImage(stitched)
            chapter_tree._status_photos[ch.url] = photo
            chapter_tree.insert("", "end", iid=ch.url, image=photo, values=(ch.name, ch.tag, ch.date), tags=tags)

    def do_hide():
        chapter_sel = chapter_tree.selection()
        if not chapter_sel:
            return
        stored = chapters_manager.get_chapters(book.id)
        url_to_ch = {ch.url: ch for ch in stored}
        hide_map = {}
        for url in chapter_sel:
            if url in url_to_ch:
                hide_map[url] = not url_to_ch[url].hidden
        hide_urls = [u for u, h in hide_map.items() if h]
        unhide_urls = [u for u, h in hide_map.items() if not h]
        if hide_urls:
            chapters_manager.set_hidden(book.id, hide_urls, hidden=True)
        if unhide_urls:
            chapters_manager.set_hidden(book.id, unhide_urls, hidden=False)
        for url, new_hidden in hide_map.items():
            if url in url_to_ch:
                url_to_ch[url].hidden = new_hidden
            if not chapter_tree.exists(url):
                continue
            if new_hidden and not see_hidden:
                chapter_tree.delete(url)
                continue
            stitched = _stitch_chapter_status(url_to_ch[url])
            chapter_tree._status_photos[url] = ImageTk.PhotoImage(stitched)
            chapter_tree.item(url, image=chapter_tree._status_photos[url], tags=("hidden",) if new_hidden else ())
        stored = chapters_manager.get_chapters(book.id)
        generate_epub(book.id, stored, book, chapters_manager)
        book.chapters_hidden = sum(1 for ch in stored if ch.hidden)
        book.chapters_fetched = sum(1 for ch in stored if ch.fetched and not ch.hidden)
        book.chapters_found = sum(1 for ch in stored if not ch.hidden)
        book.modified_at = datetime.now(timezone.utc).isoformat()
        try:
            manager.update_book(book)
        except RuntimeError as e:
            with open("debug.log", "a") as f:
                f.write(f"do_hide update_book error: {e}\n")
            messagebox.showerror("Error", f"Failed to save book data:\n{e}")
            return
        _update_book_row(book)
        for url in chapter_sel:
            if see_hidden and chapter_tree.exists(url):
                chapter_tree.selection_add(url)

    def do_fetch_all():
        stored = chapters_manager.get_chapters(book.id)
        sel_urls = chapter_tree.selection()
        if sel_urls:
            to_fetch = [(i, ch) for i, ch in enumerate(stored) if ch.url in sel_urls]
        else:
            to_fetch = [(i, ch) for i, ch in enumerate(stored)]
        if not to_fetch:
            return
        global cancel_flag, fetch_times
        cancel_flag = False
        progress_bar["maximum"] = len(to_fetch)
        progress_var.set(0)
        progress_bar.pack(side="left", fill="x", expand=True)
        eta_label.pack(side="left", padx=(8, 0))
        eta_label.configure(text="")
        abort_btn["state"] = "normal"
        for idx, (list_idx, ch) in enumerate(to_fetch):
            if cancel_flag:
                break
            t0 = time.time()
            new_html = epub_fetch_chapter(ch.url, book.id, ch.url, chapters_manager)
            elapsed = time.time() - t0
            fetch_times.append(elapsed)
            if new_html is None:
                continue
            if ch.fetched:
                old_html = chapters_manager.load_chapter_html(book.id, ch.url)
                if normalize_html(old_html or "") != new_html:
                    show_update_dialog(book.id, ch, list_idx, old_html or "", new_html, stored, ch.url)
            else:
                stored[list_idx].fetched = True
            progress_var.set(idx + 1)
            remaining = len(to_fetch) - (idx + 1)
            avg = sum(fetch_times) / len(fetch_times) if fetch_times else 0
            eta = remaining * (avg + fetch_delay / 1000)
            eta_label.configure(text=_format_eta(eta))
            root.update_idletasks()
            if idx < len(to_fetch) - 1 and not cancel_flag:
                root.update()
                time.sleep(fetch_delay / 1000)
        chapters_manager.save_chapters(book.id, stored)
        ep_path = generate_epub(book.id, stored, book, chapters_manager)
        book.chapters_fetched = sum(1 for ch in stored if ch.fetched and not ch.hidden)
        book.chapters_found = sum(1 for ch in stored if not ch.hidden)
        book.chapters_hidden = sum(1 for ch in stored if ch.hidden)
        book.modified_at = datetime.now(timezone.utc).isoformat()
        try:
            manager.update_book(book)
        except RuntimeError as e:
            with open("debug.log", "a") as f:
                f.write(f"do_fetch_all update_book error: {e}\n")
        progress_bar.pack_forget()
        eta_label.pack_forget()
        abort_btn["state"] = "disabled"
        refresh_chapter_tree()
        _update_book_row(book)

    def do_move_up():
        selected = chapter_tree.selection()
        if not selected:
            return
        chapters = chapters_manager.get_chapters(book.id)
        urls = [ch.url for ch in chapters]
        selected_set = set(selected)
        for i in range(1, len(urls)):
            if urls[i] in selected_set and urls[i - 1] not in selected_set:
                urls[i], urls[i - 1] = urls[i - 1], urls[i]
        url_to_ch = {ch.url: ch for ch in chapters}
        chapters_manager.save_chapters(book.id, [url_to_ch[u] for u in urls])
        chapters = chapters_manager.get_chapters(book.id)
        generate_epub(book.id, chapters, book, chapters_manager)
        refresh_chapter_tree()
        for url in selected:
            try:
                chapter_tree.selection_add(url)
            except Exception:
                pass

    def do_move_down():
        selected = chapter_tree.selection()
        if not selected:
            return
        chapters = chapters_manager.get_chapters(book.id)
        urls = [ch.url for ch in chapters]
        selected_set = set(selected)
        for i in range(len(urls) - 2, -1, -1):
            if urls[i] in selected_set and urls[i + 1] not in selected_set:
                urls[i], urls[i + 1] = urls[i + 1], urls[i]
        url_to_ch = {ch.url: ch for ch in chapters}
        chapters_manager.save_chapters(book.id, [url_to_ch[u] for u in urls])
        chapters = chapters_manager.get_chapters(book.id)
        generate_epub(book.id, chapters, book, chapters_manager)
        refresh_chapter_tree()
        for url in selected:
            try:
                chapter_tree.selection_add(url)
            except Exception:
                pass

    def do_open_epub():
        safe_author = re.sub(r'[\\/:*?"<>|]', "_", book.author)
        safe_title = re.sub(r'[\\/:*?"<>|]', "_", book.title)
        epub_path = BOOKS_DIR / book.id / f"{safe_author} - {safe_title}.epub"
        if epub_path.exists():
            os.startfile(epub_path)
        else:
            messagebox.showerror("Error", "No epub file found. Run Check & Fetch first.", parent=root)

    ttk.Button(btn_frame, text="Open Epub", command=do_open_epub).pack(side="left", padx=2)
    ttk.Button(btn_frame, text="Get list", command=do_get_list).pack(side="left", padx=2)
    ttk.Button(btn_frame, text="(Re)fetch", command=do_fetch_all).pack(side="left", padx=2)
    ttk.Button(btn_frame, text="\u2191", command=do_move_up, width=3).pack(side="left", padx=1)
    ttk.Button(btn_frame, text="\u2193", command=do_move_down, width=3).pack(side="left", padx=1)
    ttk.Button(btn_frame, text="Hide", command=do_hide).pack(side="left", padx=2)

    def do_tag_chapter():
        selected = chapter_tree.selection()
        if not selected:
            return
        stored = chapters_manager.get_chapters(book.id)
        url_to_ch = {ch.url: ch for ch in stored}
        first = url_to_ch.get(selected[0])
        existing_tag = first.tag if first else ""
        win = tk.Toplevel(root)
        win.title("Tag chapter")
        win.transient(root)
        win.grab_set()
        r_x, r_w, r_h = root.winfo_x(), root.winfo_width(), root.winfo_height()
        win.geometry(f"+{r_x + (r_w - 300)//2}+{root.winfo_y() + (r_h - 100)//2}")
        ttk.Label(win, text="Tag:").pack(pady=(10, 0))
        var = tk.StringVar(value=existing_tag)
        entry = ttk.Entry(win, textvariable=var, width=50)
        entry.pack(pady=4, padx=10)
        entry.select_range(0, "end")
        entry.focus()
        def save():
            tag = var.get().strip()
            for url in selected:
                ch = url_to_ch.get(url)
                if ch:
                    ch.tag = tag
            chapters_manager.save_chapters(book.id, stored)
            refresh_chapter_tree()
            win.destroy()
        ttk.Button(win, text="OK", command=save).pack(pady=4)
        win.bind("<Return>", lambda e: save())

    ttk.Button(btn_frame, text="Tag", command=do_tag_chapter).pack(side="left", padx=2)

    chapter_tree_box = ttk.Frame(detail_inner)
    chapter_tree = ttk.Treeview(chapter_tree_box, columns=("title", "tag", "date"), show="tree headings", height=8)
    chapter_tree_sb = ttk.Scrollbar(chapter_tree_box, orient="vertical", command=chapter_tree.yview)
    chapter_tree.configure(yscrollcommand=chapter_tree_sb.set)
    chapter_tree_sb.pack(side="right", fill="y")
    chapter_tree.pack(side="left", fill="both", expand=True)
    chapter_tree_box.grid(row=3, column=0, columnspan=2, sticky="nsew", pady=(4, 0))
    chapter_tree.heading("#0", text="")
    chapter_tree.heading("title", text="Title")
    chapter_tree.heading("tag", text="Tag")
    chapter_tree.heading("date", text="Date Posted")
    chapter_tree.column("#0", width=60, minwidth=55, stretch=False, anchor="center")
    chapter_tree.column("title", width=320)
    chapter_tree.column("tag", width=80, stretch=False)
    chapter_tree.column("date", width=120, stretch=False)
    if not hasattr(chapter_tree, '_status_photos'):
        chapter_tree._status_photos = {}
    chapter_tree.tag_configure("hidden", background="#e0e0e0")

    def do_chapter_context_menu(event):
        item = chapter_tree.identify_row(event.y)
        if not item:
            return
        if item not in chapter_tree.selection():
            chapter_tree.selection_set(item)
        stored = chapters_manager.get_chapters(book.id)
        url_to_ch = {ch.url: ch for ch in stored}
        ch = url_to_ch.get(item)
        is_hidden = ch.hidden if ch else False
        menu = tk.Menu(root, tearoff=0)
        menu.add_command(label="\u2191", command=do_move_up)
        menu.add_command(label="\u2193", command=do_move_down)
        menu.add_separator()
        menu.add_command(label=f"Set {'visible' if is_hidden else 'hidden'}", command=do_hide)
        menu.add_command(label="(Re)fetch", command=do_fetch_all)
        menu.add_command(label="Tag", command=do_tag_chapter)
        menu.add_command(label="Rename", command=do_rename_chapter)
        menu.add_command(label="View", command=do_view_chapter)
        menu.add_command(label="Edit", command=do_edit_chapter)
        menu.add_separator()
        menu.add_command(label="Delete chapter(s)", command=do_delete_chapters)
        menu.post(event.x_root, event.y_root)

    def do_delete_chapters():
        selected = chapter_tree.selection()
        if not selected:
            return
        count = len(selected)
        if not messagebox.askyesno("Confirm", f"Delete {count} chapter{'s' if count > 1 else ''} permanently?", parent=root):
            return
        stored = chapters_manager.get_chapters(book.id)
        remaining = [ch for ch in stored if ch.url not in selected]
        for url in selected:
            p = chapters_manager.chapter_html_path(book.id, url)
            if p.exists():
                p.unlink()
        chapters_manager.save_chapters(book.id, remaining)
        generate_epub(book.id, remaining, book, chapters_manager)
        book.chapters_fetched = sum(1 for c in remaining if c.fetched and not c.hidden)
        book.chapters_found = sum(1 for c in remaining if not c.hidden)
        book.chapters_hidden = sum(1 for c in remaining if c.hidden)
        book.modified_at = datetime.now(timezone.utc).isoformat()
        try:
            manager.update_book(book)
        except RuntimeError as e:
            with open("debug.log", "a") as f:
                f.write(f"do_delete_chapters update_book error: {e}\n")
        refresh_chapter_tree()
        _update_book_row(book)

    def do_rename_chapter():
        selected = chapter_tree.selection()
        if not selected:
            return
        if len(selected) > 1:
            messagebox.showwarning("Multiple Selection", "Only one chapter can be renamed at a time.", parent=root)
            return
        url = selected[0]
        stored = chapters_manager.get_chapters(book.id)
        for ch in stored:
            if ch.url == url:
                win = tk.Toplevel(root)
                win.title("Rename Chapter")
                win.transient(root)
                win.grab_set()
                r_x, r_w, r_h = root.winfo_x(), root.winfo_width(), root.winfo_height()
                win.geometry(f"+{r_x + (r_w - 300)//2}+{root.winfo_y() + (r_h - 100)//2}")
                ttk.Label(win, text="New name:").pack(pady=(10, 0))
                var = tk.StringVar(value=ch.name)
                entry = ttk.Entry(win, textvariable=var, width=50)
                entry.pack(pady=4, padx=10)
                entry.select_range(0, "end")
                entry.focus()
                def save():
                    name = var.get().strip()
                    if name:
                        ch.name = name
                        chapters_manager.save_chapters(book.id, stored)
                        refresh_chapter_tree()
                    win.destroy()
                ttk.Button(win, text="OK", command=save).pack(pady=4)
                win.bind("<Return>", lambda e: save())
                break

    def _rebuild_epub(stored, book):
        for ch in stored:
            path = chapters_manager.chapter_html_path(book.id, ch.url)
            if path.exists():
                ch.fetched = True
        chapters_manager.save_chapters(book.id, stored)
        generate_epub(book.id, stored, book, chapters_manager)
        book.chapters_fetched = sum(1 for c in stored if c.fetched and not c.hidden)
        book.chapters_found = sum(1 for c in stored if not c.hidden)
        book.chapters_hidden = sum(1 for c in stored if c.hidden)
        book.modified_at = datetime.now(timezone.utc).isoformat()
        try:
            manager.update_book(book)
        except RuntimeError as e:
            with open("debug.log", "a") as f:
                f.write(f"_rebuild_epub update_book error: {e}\n")
        _update_book_row(book)

    def do_edit_chapter():
        selected = chapter_tree.selection()
        if not selected:
            return
        if len(selected) > 1:
            messagebox.showwarning("Multiple Selection", "Only one chapter can be edited at a time.", parent=root)
            return
        url = selected[0]
        stored = chapters_manager.get_chapters(book.id)
        for ch in stored:
            if ch.url == url:
                path = chapters_manager.chapter_html_path(book.id, ch.url)
                if not path.exists():
                    html = epub_fetch_chapter(ch.url, book.id, ch.url, chapters_manager)
                    if html is None:
                        messagebox.showwarning("Error", "Could not fetch chapter content.", parent=root)
                        return
                    chapters_manager.save_chapter_html(book.id, ch.url, html)
                if getattr(sys, 'frozen', False):
                    subprocess.run([str(Path(sys.executable).parent / "Editor.exe"), str(path)])
                else:
                    subprocess.run([sys.executable, str(EDITOR_PATH), str(path)])
                _rebuild_epub(stored, book)
                refresh_chapter_tree()
                break

    def do_view_chapter():
        selected = chapter_tree.selection()
        if not selected:
            return
        if len(selected) > 1:
            messagebox.showwarning("Multiple Selection", "Only one chapter can be viewed at a time.", parent=root)
            return
        url = selected[0]
        stored = chapters_manager.get_chapters(book.id)
        for ch in stored:
            if ch.url == url:
                path = chapters_manager.chapter_html_path(book.id, ch.url)
                if not path.exists():
                    html = epub_fetch_chapter(ch.url, book.id, ch.url, chapters_manager)
                    if html is None:
                        messagebox.showwarning("Error", "Could not fetch chapter content.", parent=root)
                        return
                    chapters_manager.save_chapter_html(book.id, ch.url, html)
                if getattr(sys, 'frozen', False):
                    subprocess.run([str(Path(sys.executable).parent / "Editor.exe"), "--viewer", str(path)])
                else:
                    subprocess.run([sys.executable, str(EDITOR_PATH), "--viewer", str(path)])
                _rebuild_epub(stored, book)
                refresh_chapter_tree()
                break

    chapter_tree.bind("<Double-1>", lambda e: do_view_chapter())
    chapter_tree.bind("<Button-3>", do_chapter_context_menu)
    chapter_tree.bind("<<TreeviewSelect>>", update_preview_pane)
    global menu_chapter_tree
    menu_chapter_tree = chapter_tree
    chapter_tree.do_rename = do_rename_chapter
    chapter_tree.do_tag_chapter = do_tag_chapter
    chapter_tree.do_edit = do_edit_chapter
    chapter_tree.do_delete_chapters = do_delete_chapters

    refresh_chapter_tree()


def on_book_select(event):
    selection = book_tree.selection()
    if not selection:
        show_book_detail(None)
        return
    book_id = selection[0]
    book = manager.get_book(book_id)
    show_book_detail(book)


def open_edit_book():
    selection = book_tree.selection()
    if not selection:
        messagebox.showinfo("No Selection", "Select a book in the list first.")
        return
    for book_id in selection:
        book = manager.get_book(book_id)
        if book:
            open_add_book(edit_book=book)


def clone_book(book_id=None):
    if book_id is None:
        sel = book_tree.selection()
        if not sel:
            messagebox.showinfo("No Selection", "Select a book first.")
            return
        book_id = sel[0]
    src = manager.get_book(book_id)
    if not src:
        return
    if not messagebox.askyesno("Confirm", f"Clone book '{src.title}'?"):
        return
    dst = Book(
        url=src.url, title=src.title, author=src.author,
        tags=list(src.tags), status=src.status,
        has_cover=src.has_cover, chapters_fetched=src.chapters_fetched,
        chapters_found=src.chapters_found, chapters_hidden=src.chapters_hidden,
    )
    manager.add_book(dst)
    src_dir = BOOKS_DIR / src.id
    dst_dir = BOOKS_DIR / dst.id
    dst_dir.mkdir(parents=True, exist_ok=True)
    chapters = chapters_manager.get_chapters(src.id)
    chapters_manager.save_chapters(dst.id, chapters)
    src_html_dir = chapters_manager.chapter_html_dir(src.id)
    if src_html_dir.exists():
        dst_html_dir = chapters_manager.chapter_html_dir(dst.id)
        dst_html_dir.mkdir(parents=True, exist_ok=True)
        for f in src_html_dir.iterdir():
            if f.is_file():
                shutil.copy2(f, dst_html_dir / f.name)
    src_img_dir = chapters_manager.image_dir(src.id)
    if src_img_dir.exists():
        dst_img_dir = chapters_manager.image_dir(dst.id)
        dst_img_dir.mkdir(parents=True, exist_ok=True)
        for f in src_img_dir.iterdir():
            if f.is_file():
                shutil.copy2(f, dst_img_dir / f.name)
    cover = BOOKS_DIR / src.id / "cover.jpg"
    if cover.exists():
        shutil.copy2(cover, BOOKS_DIR / dst.id / "cover.jpg")
    refresh_book_list()
    if book_tree.exists(dst.id):
        book_tree.selection_set(dst.id)
        book_tree.focus(dst.id)
        book_tree.see(dst.id)
        show_book_detail(dst)


def delete_books(book_ids=None):
    if book_ids is None:
        selected = book_tree.selection()
        if not selected:
            messagebox.showinfo("No Selection", "Select at least one book first.")
            return
    else:
        selected = book_ids
    count = len(selected)
    if not messagebox.askyesno("Confirm", f"Delete {count} book{'s' if count > 1 else ''} permanently?"):
        return
    for book_id in selected:
        chapters_manager.clear_chapters(book_id)
        manager.remove_book(book_id)
    refresh_book_list()
    sel = book_tree.selection()
    if sel:
        b = manager.get_book(sel[0])
        show_book_detail(b)
    else:
        show_book_detail(None)


def check_and_fetch_selected():
    global cancel_flag, get_list_times, fetch_times
    selected = book_tree.selection()
    if not selected:
        return
    books = [manager.get_book(bid) for bid in selected]
    books = [b for b in books if b]
    if not books:
        return
    chk_btn = check_fetch_btn
    chk_btn.configure(state="disabled")
    cancel_flag = False
    abort_btn["state"] = "normal"
    progress_bar.pack(side="left", fill="x", expand=True)
    eta_label.pack(side="left", padx=(8, 0))
    try:
        # Phase 1: get list for all selected books
        progress_bar["maximum"] = len(books)
        progress_var.set(0)
        eta_label.configure(text="")
        root.update_idletasks()
        for i, book in enumerate(books):
            if cancel_flag:
                break
            t0 = time.time()
            stored_before = chapters_manager.get_chapters(book.id)
            count_before = len(stored_before)
            chapters = fetch_chapters(book.url)
            elapsed = time.time() - t0
            get_list_times.append(elapsed)
            if cancel_flag:
                break
            if chapters:
                chapters_manager.merge_chapters(book.id, chapters)
            stored = chapters_manager.get_chapters(book.id)
            if len(stored) > count_before:
                book.chapters_hidden = sum(1 for ch in stored if ch.hidden)
                book.chapters_fetched = sum(1 for ch in stored if ch.fetched and not ch.hidden)
                book.chapters_found = sum(1 for ch in stored if not ch.hidden)
                book.modified_at = datetime.now(timezone.utc).isoformat()
                try:
                    manager.update_book(book)
                except RuntimeError as e:
                    with open("debug.log", "a") as f:
                        f.write(f"check_and_fetch_selected phase1 update_book error: {e}\n")
                _update_book_row(book)
            _update_last_server_update(book)
            info = fetch_book_info(book.url)
            if info.get("badge"):
                book.badge = info["badge"]
            if info.get("tags"):
                book.tags = info["tags"]
            manager.update_book(book)
            _update_book_row(book)
            progress_var.set(i + 1)
            remaining = len(books) - (i + 1)
            avg = sum(get_list_times) / len(get_list_times) if get_list_times else 0
            eta = remaining * (avg + fetch_delay / 1000)
            eta_label.configure(text=_format_eta(eta))
            root.update_idletasks()
            if i < len(books) - 1 and not cancel_flag:
                root.update()
                time.sleep(fetch_delay / 1000)
        if cancel_flag:
            refresh_book_list()
            progress_bar.pack_forget()
            eta_label.pack_forget()
            abort_btn["state"] = "disabled"
            chk_btn.configure(state="normal")
            return
        # Phase 2: collect and fetch all unfetched chapters
        all_to_fetch = []
        book_chapters = {}
        for book in books:
            stored = chapters_manager.get_chapters(book.id)
            book_chapters[book.id] = stored
            for ch in stored:
                if not ch.fetched:
                    all_to_fetch.append((book, ch))
        if not all_to_fetch:
            progress_bar.pack_forget()
            eta_label.pack_forget()
            abort_btn["state"] = "disabled"
            chk_btn.configure(state="normal")
            return
        progress_bar["maximum"] = len(all_to_fetch)
        progress_var.set(0)
        eta_label.configure(text="")
        root.update_idletasks()
        books_with_fetches = set()
        for idx, (book, ch) in enumerate(all_to_fetch):
            if cancel_flag:
                break
            t0 = time.time()
            result = epub_fetch_chapter(ch.url, book.id, ch.url, chapters_manager)
            elapsed = time.time() - t0
            fetch_times.append(elapsed)
            if result is not None:
                stored = book_chapters[book.id]
                for sc in stored:
                    if sc.url == ch.url:
                        sc.fetched = True
                        break
                book.chapters_fetched = sum(1 for c in stored if c.fetched and not c.hidden)
                book.chapters_found = sum(1 for c in stored if not c.hidden)
                book.chapters_hidden = sum(1 for c in stored if c.hidden)
                books_with_fetches.add(book.id)
            progress_var.set(idx + 1)
            remaining = len(all_to_fetch) - (idx + 1)
            avg = sum(fetch_times) / len(fetch_times) if fetch_times else 0
            eta = remaining * (avg + fetch_delay / 1000)
            eta_label.configure(text=_format_eta(eta))
            root.update_idletasks()
            if idx < len(all_to_fetch) - 1 and not cancel_flag:
                root.update()
                time.sleep(fetch_delay / 1000)
        if cancel_flag:
            refresh_book_list()
            progress_bar.pack_forget()
            eta_label.pack_forget()
            abort_btn["state"] = "disabled"
            chk_btn.configure(state="normal")
            return
        for book in books:
            if book.id in books_with_fetches:
                stored = book_chapters[book.id]
                chapters_manager.save_chapters(book.id, stored)
                generate_epub(book.id, stored, book, chapters_manager)
                book.modified_at = datetime.now(timezone.utc).isoformat()
                try:
                    manager.update_book(book)
                except RuntimeError as e:
                    with open("debug.log", "a") as f:
                        f.write(f"check_and_fetch_selected save error: {e}\n")
                _update_book_row(book)
                session_fetched_books.add(book.id)
        refresh_book_list()
    except Exception as e:
        with open("debug.log", "a") as f:
            f.write(f"check_and_fetch_selected error: {e}\n")
    progress_bar.pack_forget()
    eta_label.pack_forget()
    abort_btn["state"] = "disabled"
    chk_btn.configure(state="normal")
    wav = BASE_DIR / "resources" / "success_longer.wav"
    if wav.exists():
        winsound.PlaySound(str(wav), winsound.SND_ASYNC)


def do_book_context_menu(event):
    item = book_tree.identify_row(event.y)
    if not item:
        return
    if item not in book_tree.selection():
        book_tree.selection_set(item)
    selected = book_tree.selection()
    menu = tk.Menu(root, tearoff=0)
    is_multi = len(selected) > 1
    if not is_multi:
        single_id = selected[0]
        book = manager.get_book(single_id)
        if not book:
            return
        menu.add_command(label="Check and fetch", command=lambda: check_and_fetch_selected())
        menu.add_command(label="Clone book", command=lambda: clone_book(single_id))
        menu.add_command(label="Edit", command=open_edit_book)
        menu.add_command(label="Cycle Status", command=lambda: cycle_status(single_id))
        menu.add_separator()
        menu.add_command(label="Open Epub", command=lambda b=book: _open_epub_or_error(b))
        menu.add_command(label="Open Folder", command=lambda b=book: os.startfile(str(BOOKS_DIR / b.id)))
        menu.add_separator()
        menu.add_command(label="Delete", command=lambda: delete_books())
    else:
        book = manager.get_book(selected[0])
        menu.add_command(label="Check and fetch", command=lambda: check_and_fetch_selected())
        if book:
            menu.add_command(label="Edit", command=open_edit_book)
            menu.add_command(label="Cycle Status", command=cycle_multi_status)
        menu.add_separator()
        menu.add_command(label="Delete", command=lambda: delete_books())
    menu.post(event.x_root, event.y_root)


def check_and_fetch_single(book_id):
    global cancel_flag, get_list_times, fetch_times
    book = manager.get_book(book_id)
    if not book:
        return
    chk_btn = check_fetch_btn
    chk_btn.configure(state="disabled")
    cancel_flag = False
    abort_btn["state"] = "normal"
    progress_bar.pack(side="left", fill="x", expand=True)
    eta_label.pack(side="left", padx=(8, 0))
    progress_bar["maximum"] = 1
    progress_var.set(0)
    eta_label.configure(text="")
    root.update_idletasks()
    try:
        if cancel_flag:
            return
        # get list
        stored_before = chapters_manager.get_chapters(book.id)
        count_before = len(stored_before)
        t0 = time.time()
        chapters = fetch_chapters(book.url)
        elapsed = time.time() - t0
        get_list_times.append(elapsed)
        if cancel_flag:
            return
        if chapters:
            chapters_manager.merge_chapters(book.id, chapters)
        stored = chapters_manager.get_chapters(book.id)
        if len(stored) > count_before:
            book.chapters_hidden = sum(1 for ch in stored if ch.hidden)
            book.chapters_fetched = sum(1 for ch in stored if ch.fetched and not ch.hidden)
            book.chapters_found = sum(1 for ch in stored if not ch.hidden)
            book.modified_at = datetime.now(timezone.utc).isoformat()
        _update_last_server_update(book)
        progress_var.set(1)
        root.update_idletasks()
        info = fetch_book_info(book.url)
        if cancel_flag:
            return
        if info.get("badge"):
            book.badge = info["badge"]
        if info.get("tags"):
            book.tags = info["tags"]
        book.modified_at = datetime.now(timezone.utc).isoformat()
        try:
            manager.update_book(book)
        except RuntimeError as e:
            with open("debug.log", "a") as f:
                f.write(f"check_and_fetch_single update_book error: {e}\n")
        _update_book_row(book)
        # fetch unfetched
        to_fetch = [(i, ch) for i, ch in enumerate(stored) if not ch.fetched]
        if not to_fetch:
            if cancel_flag:
                return
        else:
            progress_bar["maximum"] = len(to_fetch)
            progress_var.set(0)
            eta_label.configure(text="")
            root.update_idletasks()
            for idx, (list_idx, ch) in enumerate(to_fetch):
                if cancel_flag:
                    break
                t0 = time.time()
                result = epub_fetch_chapter(ch.url, book.id, ch.url, chapters_manager)
                elapsed = time.time() - t0
                fetch_times.append(elapsed)
                if result is not None:
                    stored[list_idx].fetched = True
                    book.chapters_fetched = sum(1 for c in stored if c.fetched and not c.hidden)
                    book.chapters_found = sum(1 for c in stored if not ch.hidden)
                    book.chapters_hidden = sum(1 for c in stored if c.hidden)
                    session_fetched_books.add(book.id)
                    _update_book_row(book)
                progress_var.set(idx + 1)
                remaining = len(to_fetch) - (idx + 1)
                avg = sum(fetch_times) / len(fetch_times) if fetch_times else 0
                eta = remaining * (avg + fetch_delay / 1000)
                eta_label.configure(text=_format_eta(eta))
                root.update_idletasks()
                if idx < len(to_fetch) - 1 and not cancel_flag:
                    root.update()
                    time.sleep(fetch_delay / 1000)
            if cancel_flag:
                return
            chapters_manager.save_chapters(book.id, stored)
            generate_epub(book.id, stored, book, chapters_manager)
            book.modified_at = datetime.now(timezone.utc).isoformat()
            try:
                manager.update_book(book)
            except RuntimeError as e:
                with open("debug.log", "a") as f:
                    f.write(f"check_and_fetch_single save error: {e}\n")
            _update_book_row(book)
    except Exception as e:
        with open("debug.log", "a") as f:
            f.write(f"check_and_fetch_single error: {e}\n")
    progress_bar.pack_forget()
    eta_label.pack_forget()
    abort_btn["state"] = "disabled"
    chk_btn.configure(state="normal")
    wav = BASE_DIR / "resources" / "success_longer.wav"
    if wav.exists():
        winsound.PlaySound(str(wav), winsound.SND_ASYNC)


_NEXT_STATUS = {"Inactive": "Active", "Active": "Complete", "Complete": "Inactive"}

def cycle_status(book_id):
    book = manager.get_book(book_id)
    if not book:
        return
    if book.status not in _NEXT_STATUS:
        book.status = "Active"
    book.status = _NEXT_STATUS[book.status]
    book.modified_at = datetime.now(timezone.utc).isoformat()
    try:
        manager.update_book(book)
    except RuntimeError as e:
        with open("debug.log", "a") as f:
            f.write(f"cycle_status update_book error: {e}\n")
        return
    _update_book_row(book)
    sel = book_tree.selection()
    if sel and sel[0] == book.id:
        show_book_detail(book)

def cycle_multi_status():
    for item in book_tree.selection():
        cycle_status(item)


def delete_all_chapters():
    selected = book_tree.selection()
    if not selected:
        messagebox.showinfo("No Selection", "Select at least one book first.")
        return
    count = len(selected)
    if not messagebox.askyesno("Confirm", f"Delete all chapters for {count} book{'s' if count > 1 else ''}?"):
        return
    for book_id in selected:
        book = manager.get_book(book_id)
        if book:
            chapters_manager.clear_chapters(book_id)
            book.chapters_fetched = 0
            book.chapters_found = 0
            book.chapters_hidden = 0
            try:
                manager.update_book(book)
            except RuntimeError as e:
                with open("debug.log", "a") as f:
                    f.write(f"delete_all_chapters update_book error: {e}\n")
                messagebox.showerror("Error", f"Failed to save book data:\n{e}")
                return
    refresh_book_list()
    sel = book_tree.selection()
    if sel:
        b = manager.get_book(sel[0])
        show_book_detail(b)
    else:
        show_book_detail(None)


# ---------------------------------------------------------------------------
# Preview pane helpers
# ---------------------------------------------------------------------------

class _PreviewFormatter(HTMLParser):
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
            c = html.unescape(f'&{name};')
            self._buf.append((c, set()))

    def _flush(self):
        if not self._buf:
            return
        text = ''.join(t for t, _ in self._buf).replace('\xa0', ' ')
        tags = set()
        for _, t in self._buf:
            tags.update(t)
        self.segments.append((text, tags))
        self._buf = []

    def get_result(self):
        if self._buf:
            self._flush()
        return self.segments

def _clear_preview():
    if 'preview_text' in globals() and preview_text:
        preview_text.configure(state="normal")
        preview_text.delete("1.0", "end")
        preview_text.configure(state="disabled")

def update_preview_pane(event=None):
    if not show_preview or not preview_text or not hasattr(preview_text, 'winfo_exists') or not preview_text.winfo_exists():
        _clear_preview()
        return
    ct = menu_chapter_tree
    if not ct or not ct.winfo_exists():
        _clear_preview()
        return
    sel = ct.selection()
    if len(sel) != 1:
        _clear_preview()
        return
    bs = book_tree.selection()
    if not bs:
        _clear_preview()
        return
    book = manager.get_book(bs[0])
    if not book:
        _clear_preview()
        return
    url = sel[0]
    path = chapters_manager.chapter_html_path(book.id, url)
    if not path.exists():
        _clear_preview()
        return
    try:
        doc = path.read_text(encoding="utf-8")
    except Exception:
        _clear_preview()
        return
    preview_text.configure(state="normal")
    preview_text.delete("1.0", "end")
    preview_text._preview_photos = []
    img_re = re.compile(r'<img\s+[^>]*src="([^"]+)"[^>]*>', re.IGNORECASE)
    pos = 0
    for m in img_re.finditer(doc):
        segment = doc[pos:m.start()]
        if segment:
            formatter = _PreviewFormatter()
            formatter.feed(segment)
            for text, tags in formatter.get_result():
                if tags:
                    preview_text.insert("end", text, tuple(tags))
                elif text:
                    preview_text.insert("end", text)
        src = m.group(1)
        img_path = BOOKS_DIR / book.id / src
        if HAS_PIL and img_path.exists():
            try:
                img = Image.open(img_path)
                mw = max(preview_text.winfo_width() - 20, 100)
                if img.width > mw:
                    ratio = mw / img.width
                    img = img.resize((mw, max(int(img.height * ratio), 12)), Image.LANCZOS)
                photo = ImageTk.PhotoImage(img)
                preview_text._preview_photos.append(photo)
                preview_text.image_create("end", image=photo)
                preview_text.insert("end", "\n")
            except Exception:
                preview_text.insert("end", f"[{Path(src).name}]")
        else:
            preview_text.insert("end", f"[{Path(src).name}]")
        pos = m.end()
    segment = doc[pos:]
    if segment:
        formatter = _PreviewFormatter()
        formatter.feed(segment)
        for text, tags in formatter.get_result():
            if tags:
                preview_text.insert("end", text, tuple(tags))
            elif text:
                preview_text.insert("end", text)
    preview_text.configure(state="disabled")

def run_headless_update(do_beep=False, show_output=False):
    global fetch_delay
    print("=" * 60)
    print("  RoyalRips Headless Update")
    print("=" * 60)
    books = [b for b in manager.all_books() if b.status == "Active"]
    print(f"\nBooks to check: {len(books)}")
    books_updated = 0
    chapters_ok = 0
    chapters_failed = 0
    if not books:
        print("Nothing to do.")
        log_operation(f"Headless update: 0 books, nothing to do")
        return

    # Phase 1: get chapter list for each book
    print("\n--- Phase 1: Checking books ---")
    for i, book in enumerate(books):
        print(f"[{i+1}/{len(books)}] {book.title}")
        stored_before = chapters_manager.get_chapters(book.id)
        count_before = len(stored_before)
        try:
            chapters = fetch_chapters(book.url)
        except Exception as e:
            print(f"  SKIP - fetch failed: {e}")
            continue
        if chapters:
            chapters_manager.merge_chapters(book.id, chapters)
        stored = chapters_manager.get_chapters(book.id)
        if len(stored) > count_before:
            new_count = len(stored) - count_before
            books_updated += 1
            print(f"  {new_count} new chapter(s) found")
            book.chapters_hidden = sum(1 for ch in stored if ch.hidden)
            book.chapters_fetched = sum(1 for ch in stored if ch.fetched and not ch.hidden)
            book.chapters_found = sum(1 for ch in stored if not ch.hidden)
            book.modified_at = datetime.now(timezone.utc).isoformat()
            try:
                manager.update_book(book)
            except RuntimeError as e:
                print(f"  Error saving book: {e}")
        _update_last_server_update(book)
        try:
            info = fetch_book_info(book.url)
            if info.get("badge"):
                book.badge = info["badge"]
            if info.get("tags"):
                book.tags = info["tags"]
            manager.update_book(book)
        except Exception as e:
            print(f"  Error fetching book info: {e}")
        if i < len(books) - 1:
            time.sleep(fetch_delay / 1000)

    # Phase 2: fetch all unfetched chapters
    print("\n--- Phase 2: Fetching chapters ---")
    all_to_fetch = []
    book_chapters = {}
    for book in books:
        stored = chapters_manager.get_chapters(book.id)
        book_chapters[book.id] = stored
        for ch in stored:
            if not ch.fetched:
                all_to_fetch.append((book, ch))
    if not all_to_fetch:
        print("All chapters already fetched.")
    else:
        print(f"Chapters to fetch: {len(all_to_fetch)}")
        books_with_fetches = set()
        fetch_times = []
        for idx, (book, ch) in enumerate(all_to_fetch):
            print(f"  [{idx+1}/{len(all_to_fetch)}] {ch.name}", end="", flush=True)
            t0 = time.time()
            try:
                result = epub_fetch_chapter(ch.url, book.id, ch.url, chapters_manager)
            except Exception as e:
                print(f" - ERROR: {e}")
                continue
            elapsed = time.time() - t0
            fetch_times.append(elapsed)
            if result is not None:
                stored = book_chapters[book.id]
                for sc in stored:
                    if sc.url == ch.url:
                        sc.fetched = True
                        break
                book.chapters_fetched = sum(1 for c in stored if c.fetched and not c.hidden)
                book.chapters_found = sum(1 for c in stored if not c.hidden)
                book.chapters_hidden = sum(1 for c in stored if c.hidden)
                books_with_fetches.add(book.id)
                chapters_ok += 1
                print(f" - OK ({elapsed:.1f}s)", end="")
            else:
                chapters_failed += 1
                print(f" - FAILED", end="")
            remaining = len(all_to_fetch) - (idx + 1)
            if fetch_times:
                avg = sum(fetch_times) / len(fetch_times)
                eta = remaining * (avg + fetch_delay / 1000)
                print(f", ETA: {_format_eta(eta)}")
            else:
                print()
            if idx < len(all_to_fetch) - 1:
                time.sleep(fetch_delay / 1000)

        # Save and generate epubs
        print("\n--- Saving and generating epubs ---")
        for book in books:
            if book.id in books_with_fetches:
                stored = book_chapters[book.id]
                chapters_manager.save_chapters(book.id, stored)
                try:
                    epub_path = generate_epub(book.id, stored, book, chapters_manager)
                    if epub_path:
                        print(f"  {book.title} - EPUB generated")
                    else:
                        print(f"  {book.title} - EPUB skipped (missing dependencies)")
                except Exception as e:
                    print(f"  {book.title} - EPUB error: {e}")
                book.modified_at = datetime.now(timezone.utc).isoformat()
                try:
                    manager.update_book(book)
                except RuntimeError as e:
                    print(f"  Error saving book: {e}")
            else:
                print(f"  {book.title} - no new chapters")

    print("\n" + "=" * 60)
    print("  Update complete")
    print("=" * 60)
    log_operation(f"Headless update: {len(books)} book(s), {books_updated} updated, {chapters_ok} fetched, {chapters_failed} failed")
    if do_beep:
        winsound.PlaySound(str(BASE_DIR / "resources" / "success_longer.wav"), winsound.SND_ASYNC)


def _get_last_backup_date():
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    backups = sorted(BACKUP_DIR.glob("Backup *.zip"), key=lambda f: f.stat().st_mtime, reverse=True)
    if backups:
        return datetime.fromtimestamp(backups[0].stat().st_mtime)
    return None

def is_backup_due():
    if not backup_active:
        return False
    last = _get_last_backup_date()
    if last is None:
        return True
    return (datetime.now() - last).days >= backup_days

def _create_backup_zip(state):
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    zip_name = f"Backup {now.strftime('%Y-%m-%d %H%M')}.zip"
    zip_path = BACKUP_DIR / zip_name
    items = []
    for path in [SETTINGS_FILE, EDITOR_SETTINGS_FILE]:
        if path.exists():
            items.append((path, path.name))
    if BOOKS_DIR.exists():
        for entry in sorted(BOOKS_DIR.rglob("*")):
            if entry.is_file():
                items.append((entry, str(entry.relative_to(BOOKS_DIR.parent))))
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        total = len(items)
        for idx, (full_path, arc_name) in enumerate(items, 1):
            if state.get("cancel"):
                zf.close()
                zip_path.unlink(missing_ok=True)
                return None
            zf.write(full_path, arc_name)
            state["count"] = idx
            if not state.get("nogui"):
                root.after(0, lambda c=idx: progress_var.set(c))
            elif idx % 10 == 0 or idx == total:
                print(f"[Backup] {idx}/{total} files...")
    backups = sorted(BACKUP_DIR.glob("Backup *.zip"), key=lambda f: f.stat().st_mtime, reverse=True)
    for old in backups[backup_keep:]:
        old.unlink()
    return zip_path


if len(sys.argv) > 1 and '--checkfetch' in sys.argv:
    custom_delay = fetch_delay
    do_beep = False
    show_output = False
    skip_backup = False
    arg_i = 1
    while arg_i < len(sys.argv):
        arg = sys.argv[arg_i]
        if arg == '--delay' and arg_i + 1 < len(sys.argv):
            try:
                custom_delay = int(sys.argv[arg_i + 1])
                arg_i += 1
            except ValueError:
                pass
        elif arg == '--beep':
            do_beep = True
        elif arg == '--showoutput':
            show_output = True
        elif arg == '--nobackup':
            skip_backup = True
        arg_i += 1
    if not skip_backup and backup_active and is_backup_due():
        last = _get_last_backup_date()
        if last:
            days_since = (datetime.now() - last).days
            print(f"[Backup] Last backup: {last}, days since: {days_since}")
        else:
            print("[Backup] No previous backup found")
        print("[Backup] Starting backup...")
        log_operation("Backup started (headless)")
        state = {"cancel": False, "count": 0, "nogui": True}
        path = _create_backup_zip(state)
        if path:
            print(f"[Backup] Backup complete: {path.name}")
            log_operation(f"Backup complete: {path.name}")
        else:
            print("[Backup] Backup failed or cancelled")
            log_operation("Backup failed or cancelled")
    else:
        if skip_backup:
            print("[Backup] Skipped (--nobackup)")
        elif not backup_active:
            print("[Backup] Skipped (backup inactive)")
        else:
            last = _get_last_backup_date()
            if last:
                days_since = (datetime.now() - last).days
                print(f"[Backup] Not due: last backup {days_since} day(s) ago (need {backup_days})")
            else:
                print("[Backup] Not due (no previous backup)")
    log_operation("Headless update started")
    old_delay = fetch_delay
    fetch_delay = custom_delay
    run_headless_update(do_beep=do_beep, show_output=show_output)
    fetch_delay = old_delay
    log_operation("Headless update finished")
    sys.exit(0)


root = tk.Tk()
root.title("RoyalRips")

def _tk_exception_logger(exc_type, exc_value, exc_tb):
    import traceback
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    log_path = LOGS_DIR / f"crash_{now.strftime('%Y-%m-%d %H%M%S')}.txt"
    try:
        with open(log_path, "w", encoding="utf-8") as f:
            traceback.print_exception(exc_type, exc_value, exc_tb, file=f)
    except Exception:
        pass

root.report_callback_exception = _tk_exception_logger
ico = BASE_DIR / "resources" / "icon.ico"
if ico.exists():
    try:
        from PIL import Image, ImageTk
        img = Image.open(ico)
        root.tk.call("wm", "iconphoto", root._w, "-default", ImageTk.PhotoImage(img))
    except Exception:
        try:
            root.iconbitmap(str(ico))
        except Exception:
            pass
style = ttk.Style()
def _apply_table_font():
    style.configure("Treeview", font=("Segoe UI Emoji", table_font_size))
    style.configure("Treeview.Heading", font=("Segoe UI", table_font_size))

_apply_table_font()

saved_geometry = settings["Window"].get("geometry", "")
if saved_geometry:
    root.geometry(saved_geometry)
else:
    root.geometry("1500x560")

def _adjust_table_font(delta):
    global table_font_size
    new_size = max(6, min(24, table_font_size + delta))
    if new_size == table_font_size:
        return
    table_font_size = new_size
    _apply_table_font()

split_pos = int(settings["Window"].get("split", 500))
split_preview = int(settings["Window"].get("split_preview", "500"))

def on_close():
    global _backup_after_id
    if _backup_after_id is not None:
        root.after_cancel(_backup_after_id)
        _backup_after_id = None
    settings["Window"]["geometry"] = root.geometry()
    save_split()
    if show_preview and str(preview_frame._w) in paned.panes():
        try:
            idx = list(paned.panes()).index(str(preview_frame._w))
            if idx > 0:
                settings["Window"]["preview_width"] = str(paned.sashpos(idx - 1))
        except Exception:
            pass
    settings["Window"]["preview_zoom"] = str(preview_zoom)
    settings["Window"]["table_font_size"] = str(table_font_size)
    settings["Window"]["delay"] = str(fetch_delay)
    if "Backup" not in settings:
        settings["Backup"] = {}
    settings["Backup"]["active"] = "true" if backup_active else "false"
    settings["Backup"]["days_between"] = str(backup_days)
    settings["Backup"]["keep"] = str(backup_keep)
    save_settings(settings)
    root.destroy()

root.protocol("WM_DELETE_WINDOW", on_close)

menubar = tk.Menu(root)
root.config(menu=menubar)

books_menu = tk.Menu(menubar, tearoff=0)
books_menu.add_command(label="Add Book", command=open_add_book)
books_menu.add_command(label="Edit Book", command=open_edit_book)
books_menu.add_command(label="Clone Book", command=lambda: clone_book())
books_menu.add_separator()
books_menu.add_command(label="Delete Book(s)", command=delete_books)
menubar.add_cascade(label="Books", menu=books_menu)

chapters_menu = tk.Menu(menubar, tearoff=0)
chapters_menu.add_command(label="Rename", command=lambda: (menu_chapter_tree.do_rename() if menu_chapter_tree and hasattr(menu_chapter_tree, 'do_rename') else None))
chapters_menu.add_command(label="Tag", command=lambda: (menu_chapter_tree.do_tag_chapter() if menu_chapter_tree and hasattr(menu_chapter_tree, 'do_tag_chapter') else None))
chapters_menu.add_command(label="Edit", command=lambda: (menu_chapter_tree.do_edit() if menu_chapter_tree and hasattr(menu_chapter_tree, 'do_edit') else None))
chapters_menu.add_separator()
chapters_menu.add_command(label="Delete chapter(s)", command=lambda: (menu_chapter_tree.do_delete_chapters() if menu_chapter_tree and hasattr(menu_chapter_tree, 'do_delete_chapters') else None))
chapters_menu.add_command(label="Delete all chapters", command=delete_all_chapters)
menubar.add_cascade(label="Chapters", menu=chapters_menu)

settings_menu = tk.Menu(menubar, tearoff=0)
menubar.add_cascade(label="Settings", menu=settings_menu)

def toggle_see_hidden():
    global see_hidden
    see_hidden = not see_hidden
    label = f"See hidden: {'\u2714' if see_hidden else '\u2718'}"
    settings_menu.entryconfig(0, label=label)
    settings["Window"]["see_hidden"] = "true" if see_hidden else "false"
    settings["Window"]["delay"] = str(fetch_delay)
    selection = book_tree.selection()
    if selection:
        book = manager.get_book(selection[0])
        if book:
            show_book_detail(book)

def set_delay():
    global fetch_delay
    win = tk.Toplevel(root)
    win.title("Fetch Delay")
    win.resizable(False, False)
    win.transient(root)
    win.grab_set()
    win.update_idletasks()
    r_x, r_y, r_w, r_h = root.winfo_x(), root.winfo_y(), root.winfo_width(), root.winfo_height()
    w_w, w_h = 280, 120
    win.geometry(f"+{r_x + (r_w - w_w)//2}+{r_y + (r_h - w_h)//2}")

    ttk.Label(win, text="Delay between fetches (msec):").pack(pady=(10, 0))
    var = tk.StringVar(value=str(fetch_delay))
    entry = ttk.Entry(win, textvariable=var, width=10)
    entry.pack(pady=4)
    entry.select_range(0, "end")
    entry.focus()

    def save():
        global fetch_delay
        try:
            val = int(var.get().strip())
            if val < 0:
                raise ValueError
            fetch_delay = val
            settings["Window"]["delay"] = str(val)
            win.destroy()
        except ValueError:
            messagebox.showwarning("Invalid", "Enter a non-negative integer.", parent=win)

    ttk.Button(win, text="OK", command=save).pack(pady=4)
    win.bind("<Return>", lambda e: save())


def show_parameters():
    msg = (
        "RoyalRips Command Line Parameters\n\n"
        "  --checkfetch    Run headless check-and-fetch and exit (silent)\n"
        "  --delay <ms>    Override fetch delay (msec)\n"
        "  --beep          Play sound when update completes\n"
        "  --showoutput    Show console output (use with --checkfetch)\n"
        "  --nobackup      Skip backup when used with --checkfetch\n\n"
        "Examples:\n"
        "  RoyalRips.exe --checkfetch\n"
        "  RoyalRips.exe --checkfetch --delay 1000 --beep\n"
        "  RoyalRips.exe --checkfetch --showoutput"
    )
    messagebox.showinfo("Parameters", msg, parent=root)


def _count_backup_files():
    count = 0
    for path in [SETTINGS_FILE, EDITOR_SETTINGS_FILE]:
        if path.exists():
            count += 1
    if BOOKS_DIR.exists():
        for entry in BOOKS_DIR.rglob("*"):
            if entry.is_file():
                count += 1
    return count


def _finish_backup_ui(msg, success=False):
    global _backup_thread, _backup_state
    progress_bar.stop()
    progress_bar.pack_forget()
    eta_label.pack_forget()
    abort_btn.configure(state="disabled")
    progress_bar.configure(mode="determinate")
    _backup_thread = None
    _backup_state = None
    if success:
        try:
            winsound.PlaySound(str(BASE_DIR / "resources" / "success_longer.wav"), winsound.SND_ASYNC)
        except Exception:
            pass
    elif "cancelled" in msg.lower():
        pass
    else:
        try:
            messagebox.showerror("Backup", msg, parent=root)
        except (tk.TclError, AttributeError):
            print(f"[Backup] {msg}")

def _do_backup():
    global _backup_thread, _backup_state
    if nobackup or (_backup_thread and _backup_thread.is_alive()):
        return
    total = _count_backup_files()
    if total == 0:
        try:
            messagebox.showinfo("Backup", "Nothing to backup.", parent=root)
        except (tk.TclError, AttributeError):
            print("[Backup] Nothing to backup.")
        return
    progress_bar.configure(mode="determinate")
    progress_bar["maximum"] = total
    progress_var.set(0)
    progress_bar.pack(side="left", fill="x", expand=True)
    abort_btn.configure(state="normal")
    _backup_state = {"cancel": False, "count": 0}

    def task():
        try:
            path = _create_backup_zip(_backup_state)
            if path is None:
                root.after(0, lambda: _finish_backup_ui("Backup cancelled"))
            else:
                root.after(0, lambda: _finish_backup_ui(f"Backup complete: {path.name}", success=True))
        except Exception as e:
            root.after(0, lambda: _finish_backup_ui(f"Backup failed: {e}"))

    _backup_thread = threading.Thread(target=task, daemon=True)
    _backup_thread.start()
    try:
        messagebox.showinfo("Backup", "Starting backup...", parent=root)
    except (tk.TclError, AttributeError):
        print("[Backup] Starting backup...")

def _check_backup_needed():
    global _backup_after_id
    if not nobackup and is_backup_due():
        _do_backup()
    _backup_after_id = root.after(3600000, _check_backup_needed)

def toggle_backup_active():
    global backup_active
    backup_active = not backup_active
    backups_menu.entryconfig(0, label=f"Active: {'\u2714' if backup_active else '\u2718'}")

def set_backup_days():
    global backup_days
    win = tk.Toplevel(root)
    win.title("Backup Days")
    win.resizable(False, False)
    win.transient(root)
    win.grab_set()
    win.update_idletasks()
    r_x, r_y, r_w, r_h = root.winfo_x(), root.winfo_y(), root.winfo_width(), root.winfo_height()
    w_w, w_h = 280, 120
    win.geometry(f"+{r_x + (r_w - w_w)//2}+{r_y + (r_h - w_h)//2}")
    ttk.Label(win, text="Days between backups:").pack(pady=(10, 0))
    var = tk.StringVar(value=str(backup_days))
    entry = ttk.Entry(win, textvariable=var, width=10)
    entry.pack(pady=4)
    entry.select_range(0, "end")
    entry.focus()

    def save():
        global backup_days
        try:
            val = int(var.get().strip())
            if val < 1:
                raise ValueError
            backup_days = val
            backups_menu.entryconfig(1, label=f"Days between: {backup_days}")
            win.destroy()
        except ValueError:
            messagebox.showwarning("Invalid", "Enter a positive integer.", parent=win)

    ttk.Button(win, text="OK", command=save).pack(pady=4)
    win.bind("<Return>", lambda e: save())


def toggle_fetch_on_start():
    global fetch_on_start
    fetch_on_start = not fetch_on_start
    settings_menu.entryconfig(5, label=f"Check and fetch on start: {'\u2714' if fetch_on_start else '\u2718'}")
    settings["Window"]["fetch_on_start"] = "true" if fetch_on_start else "false"

def toggle_show_preview():
    global show_preview, split_pos, split_preview
    show_preview = not show_preview
    label = f"Show Preview: {'\u2714' if show_preview else '\u2718'}"
    settings_menu.entryconfig(1, label=label)
    settings["Window"]["show_preview"] = "true" if show_preview else "false"

    try:
        current = paned.sashpos(0)
        if current > 50:
            if show_preview:
                split_pos = current
                settings["Window"]["split"] = str(current)
                restore_val = split_preview
            else:
                split_preview = current
                settings["Window"]["split_preview"] = str(current)
                restore_val = split_pos
        else:
            restore_val = 500
    except Exception:
        restore_val = 500

    if show_preview:
        paned.tk.call(paned._w, "add", preview_frame._w, "-weight", 0)
        paned.update_idletasks()
        paned.sashpos(0, max(200, restore_val))
        try:
            idx = list(paned.panes()).index(str(preview_frame._w))
            if idx > 0:
                paned.sashpos(idx - 1, max(preview_width, 150))
        except Exception:
            pass
    else:
        paned.forget(preview_frame)
        paned.sashpos(0, max(200, restore_val))

    update_preview_pane()

init_see_label = f"See hidden: {'\u2714' if see_hidden else '\u2718'}"
settings_menu.add_command(label=init_see_label, command=toggle_see_hidden)
init_preview_label = f"Show Preview: {'\u2714' if show_preview else '\u2718'}"
settings_menu.add_command(label=init_preview_label, command=toggle_show_preview)
settings_menu.add_command(label="Table Fontsize +", command=lambda: _adjust_table_font(1))
settings_menu.add_command(label="Table Fontsize -", command=lambda: _adjust_table_font(-1))
settings_menu.add_command(label="Delay...", command=set_delay)
init_fetch_label = f"Check and fetch on start: {'\u2714' if fetch_on_start else '\u2718'}"
settings_menu.add_command(label=init_fetch_label, command=toggle_fetch_on_start)

settings_menu.add_separator()
backups_menu = tk.Menu(settings_menu, tearoff=0)
backups_menu.add_command(label=f"Active: {'\u2714' if backup_active else '\u2718'}", command=toggle_backup_active)
backups_menu.add_command(label=f"Days between: {backup_days}", command=set_backup_days)
backups_menu.add_command(label="Create Backup Now", command=_do_backup)
settings_menu.add_cascade(label="Backups", menu=backups_menu)

about_menu = tk.Menu(menubar, tearoff=0)
about_menu.add_command(label="GitHub", command=lambda: webbrowser.open("https://github.com/opheophe/RoyalRips"))
about_menu.add_command(label="Open Folder", command=lambda: os.startfile(PROGRAM_DIR))
about_menu.add_separator()
about_menu.add_command(label="Parameters", command=show_parameters)
menubar.add_cascade(label="Info", menu=about_menu)

paned = ttk.PanedWindow(root, orient="horizontal")
paned.pack(fill="both", expand=True, padx=4, pady=4)

book_frame = ttk.Frame(paned)
paned.tk.call(paned._w, "add", book_frame._w, "-weight", 1)

progress_var = tk.IntVar(value=0)
progress_frame = ttk.Frame(book_frame)
progress_frame.pack(fill="x", pady=(0, 2))
progress_bar = ttk.Progressbar(progress_frame, variable=progress_var, maximum=100)
progress_bar.pack(side="left", fill="x", expand=True)
progress_bar.pack_forget()
eta_label = ttk.Label(progress_frame, text="")
eta_label.pack(side="left", padx=(8, 0))
eta_label.pack_forget()

def do_abort():
    global cancel_flag
    cancel_flag = True
    if _backup_state is not None:
        _backup_state["cancel"] = True
    abort_btn["state"] = "disabled"

abort_btn = ttk.Button(progress_frame, text="Abort", command=do_abort, state="disabled")
abort_btn.pack(side="right", padx=(4, 0))

check_fetch_btn = ttk.Button(book_frame, text="Check and fetch", command=lambda: check_and_fetch(check_fetch_btn))
check_fetch_btn.pack(fill="x", pady=(0, 2))

book_tree_box = ttk.Frame(book_frame)
book_tree = ttk.Treeview(book_tree_box, columns=("author", "title", "badge", "chapters"), show="tree headings")
book_tree_sb = ttk.Scrollbar(book_tree_box, orient="vertical", command=book_tree.yview)
book_tree.configure(yscrollcommand=book_tree_sb.set)
book_tree_sb.pack(side="right", fill="y")
book_tree.pack(side="left", fill="both", expand=True)
book_tree_box.pack(fill="both", expand=True)
book_tree.heading("#0", text="")
book_tree.heading("author", text="Author", command=lambda: _sort_toggle("author"))
book_tree.heading("title", text="Title", command=lambda: _sort_toggle("title"))
book_tree.heading("badge", text="Badge", command=lambda: _sort_toggle("badge"))
book_tree.heading("chapters", text="Chapters", command=lambda: _sort_toggle("chapters"))
book_tree.column("#0", width=65, minwidth=65, stretch=False, anchor="center")
book_tree.column("author", width=120)
book_tree.column("title", width=200)
book_tree.column("badge", width=90, stretch=False)
book_tree.column("chapters", width=100, stretch=False)
book_tree.tag_configure("session_fetched", background="#ffff99")
book_tree.bind("<<TreeviewSelect>>", on_book_select)
book_tree.bind("<Button-3>", do_book_context_menu)

def _sort_toggle(col):
    global _sort_col, _sort_rev
    if _sort_col == col:
        _sort_rev = not _sort_rev
    else:
        _sort_col = col
        _sort_rev = False
    refresh_book_list()

detail_frame = ttk.Frame(paned)
paned.tk.call(paned._w, "add", detail_frame._w, "-weight", 1)

detail_inner = ttk.Frame(detail_frame, padding=8)
detail_inner.pack(fill="both", expand=True)

# Preview pane (rightmost)
preview_frame = ttk.Frame(paned)
preview_inner = ttk.Frame(preview_frame, padding=8)
preview_inner.pack(fill="both", expand=True)
preview_header_frame = ttk.Frame(preview_inner)
preview_header_frame.pack(fill="x")
ttk.Label(preview_header_frame, text="Preview", font=("", 10, "bold")).pack(side="left")
PREVIEW_ZOOM_MIN, PREVIEW_ZOOM_MAX = -5, 10
preview_zoom_label = ttk.Label(preview_header_frame, text="", width=5, anchor="center")
preview_zoom_label.pack(side="right")
preview_zoom_in_btn = ttk.Button(preview_header_frame, text="+", width=3, command=lambda: _preview_zoom_step(1))
preview_zoom_in_btn.pack(side="right", padx=1)
preview_zoom_out_btn = ttk.Button(preview_header_frame, text="\u2212", width=3, command=lambda: _preview_zoom_step(-1))
preview_zoom_out_btn.pack(side="right", padx=1)

preview_text_frame = ttk.Frame(preview_inner)
preview_text_frame.pack(fill="both", expand=True)
preview_text = tk.Text(preview_text_frame, wrap="word", state="disabled", font=("Segoe UI", 10))
preview_sb = ttk.Scrollbar(preview_text_frame, orient="vertical", command=preview_text.yview)
preview_text.configure(yscrollcommand=preview_sb.set)
preview_sb.pack(side="right", fill="y")
preview_text.pack(side="left", fill="both", expand=True)

preview_text.tag_configure("preview_bold", font=("Segoe UI", 10, "bold"))
preview_text.tag_configure("preview_italic", font=("Segoe UI", 10, "italic"))
preview_text.tag_configure("preview_underline", underline=True)
preview_text.tag_configure("preview_h1", font=("Segoe UI", 16, "bold"), spacing3=8)
preview_text.tag_configure("preview_h2", font=("Segoe UI", 14, "bold"), spacing3=6)
preview_text.tag_configure("preview_h3", font=("Segoe UI", 12, "bold"), spacing3=4)
preview_text.tag_configure("preview_h4", font=("Segoe UI", 11, "bold"), spacing3=4)
preview_text.tag_configure("preview_h5", font=("Segoe UI", 10, "bold"), spacing3=2)
preview_text.tag_configure("preview_h6", font=("Segoe UI", 10, "bold"), spacing3=2)

def _preview_apply_zoom():
    size = 10 + preview_zoom
    preview_text.configure(font=("Segoe UI", size))
    preview_text.tag_configure("preview_bold", font=("Segoe UI", size, "bold"))
    preview_text.tag_configure("preview_italic", font=("Segoe UI", size, "italic"))
    preview_text.tag_configure("preview_h1", font=("Segoe UI", size + 6, "bold"), spacing3=8)
    preview_text.tag_configure("preview_h2", font=("Segoe UI", size + 4, "bold"), spacing3=6)
    preview_text.tag_configure("preview_h3", font=("Segoe UI", size + 2, "bold"), spacing3=4)
    preview_text.tag_configure("preview_h4", font=("Segoe UI", size + 1, "bold"), spacing3=4)
    preview_text.tag_configure("preview_h5", font=("Segoe UI", size, "bold"), spacing3=2)
    preview_text.tag_configure("preview_h6", font=("Segoe UI", size, "bold"), spacing3=2)
    pct = (10 + preview_zoom) * 10
    preview_zoom_label.configure(text=f"{pct}%")
    preview_zoom_out_btn.configure(state="disabled" if preview_zoom == PREVIEW_ZOOM_MIN else "normal")
    preview_zoom_in_btn.configure(state="disabled" if preview_zoom == PREVIEW_ZOOM_MAX else "normal")

def _preview_zoom_step(direction):
    global preview_zoom
    new_zoom = max(PREVIEW_ZOOM_MIN, min(PREVIEW_ZOOM_MAX, preview_zoom + direction))
    if new_zoom == preview_zoom:
        return
    preview_zoom = new_zoom
    _preview_apply_zoom()

_preview_apply_zoom()

def _preview_zoom_wheel(event):
    if event.state & 0x4:
        _preview_zoom_step(1 if event.delta > 0 else -1)
        return "break"

preview_text.bind("<Control-MouseWheel>", _preview_zoom_wheel)
preview_text.bind("<Control-plus>", lambda e: (_preview_zoom_step(1), "break")[1])
preview_text.bind("<Control-KP_Add>", lambda e: (_preview_zoom_step(1), "break")[1])
preview_text.bind("<Control-minus>", lambda e: (_preview_zoom_step(-1), "break")[1])
preview_text.bind("<Control-KP_Subtract>", lambda e: (_preview_zoom_step(-1), "break")[1])
if show_preview:
    paned.tk.call(paned._w, "add", preview_frame._w, "-weight", 0)

root.after(100, lambda: paned.sashpos(0, max(200, split_preview if show_preview else split_pos)))

def save_split(event=None):
    try:
        pos = paned.sashpos(0)
        if pos > 50:
            key = "split_preview" if (show_preview and str(preview_frame._w) in paned.panes()) else "split"
            settings["Window"][key] = str(pos)
    except Exception:
        pass

def _set_initial_sash(event=None):
    root.unbind("<Map>")
    root.update_idletasks()
    init_val = split_preview if show_preview else split_pos
    paned.sashpos(0, max(200, init_val))
    if show_preview and str(preview_frame._w) in paned.panes():
        try:
            idx = list(paned.panes()).index(str(preview_frame._w))
            if idx > 0:
                paned.sashpos(idx - 1, max(preview_width, 150))
        except Exception:
            pass

root.bind("<Map>", _set_initial_sash)

refresh_book_list()

if fetch_on_start:
    root.after(500, lambda: check_and_fetch(check_fetch_btn))

root.after(5000, _check_backup_needed)

root.mainloop()
