import os
import webbrowser
import configparser
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from pathlib import Path
from datetime import datetime, timezone
from Books import BooksManager, Book, Chapter, fetch_book_info, fetch_cover_image, fetch_chapters, ChaptersManager

manager = BooksManager()
chapters_manager = ChaptersManager()

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

SETTINGS_FILE = Path(__file__).parent / "Settings.ini"

def load_settings():
    config = configparser.ConfigParser()
    config.read_dict({"Window": {"width": "900", "height": "600", "split": "500", "see_hidden": "true"}})
    if SETTINGS_FILE.exists():
        config.read(SETTINGS_FILE)
    return config

def save_settings(config):
    with open(SETTINGS_FILE, "w") as f:
        config.write(f)

settings = load_settings()
see_hidden = settings["Window"].get("see_hidden", "true") == "true"
fetch_delay = int(settings["Window"].get("delay", "4000"))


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
    status_var = tk.StringVar()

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

    ttk.Label(frame, text="Tags:").grid(row=3, column=1, sticky="w")
    tags_entry = ttk.Entry(frame, textvariable=tags_var, width=60)
    tags_entry.grid(row=3, column=2, padx=(4, 0), sticky="ew")

    status_label = ttk.Label(frame, textvariable=status_var, foreground="gray")
    status_label.grid(row=4, column=2, sticky="w")

    fetch_active_var = tk.BooleanVar(value=edit_book.fetch_active if is_edit else True)
    complete_var = tk.BooleanVar(value=edit_book.complete if is_edit else False)
    toggles_frame = ttk.Frame(frame)
    toggles_frame.grid(row=5, column=1, columnspan=2, sticky="w", pady=(4, 0))
    ttk.Checkbutton(toggles_frame, text="Fetch active", variable=fetch_active_var).pack(side="left", padx=(0, 12))
    ttk.Checkbutton(toggles_frame, text="Complete", variable=complete_var).pack(side="left")

    frame.columnconfigure(2, weight=1)

    def do_fetch():
        url = url_var.get().strip()
        if not url:
            return
        status_var.set("Fetching...")
        root.update_idletasks()
        info = fetch_book_info(url)
        if info["title"]:
            title_var.set(info["title"])
        if info["author"]:
            author_var.set(info["author"])
        if info["tags"]:
            tags_var.set(", ".join(info["tags"]))
        if info["cover_url"]:
            data = fetch_cover_image(info["cover_url"])
            if data:
                cover_data["raw_bytes"] = data
                _display_cover(data)
        if info["title"] or info["author"] or info["tags"]:
            status_var.set("Fetched successfully")
        else:
            status_var.set("Could not auto-fetch \u2013 enter manually")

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
                            fetch_active=fetch_active_var.get(),
                            complete=complete_var.get(),
                            id=edit_book.id, created_at=edit_book.created_at)
                manager.update_book(book)
            else:
                book = Book(url=url, title=title, author=author, tags=tags,
                            has_cover=cover_data["raw_bytes"] is not None,
                            fetch_active=fetch_active_var.get(),
                            complete=complete_var.get())
                manager.add_book(book)
            if cover_data["raw_bytes"]:
                manager.save_cover(book.id, cover_data["raw_bytes"])
            win.destroy()
            refresh_book_list()
        except Exception as e:
            messagebox.showerror("Error", f"Could not save book:\n{e}", parent=win)

    btn_frame = ttk.Frame(frame)
    btn_frame.grid(row=6, column=1, columnspan=2, pady=(6, 0))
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
    try:
        books = sorted(books, key=lambda b: (b.author.lower(), b.title.lower()))
    except Exception as e:
        with open("debug.log", "a") as f:
            f.write(f"sort error: {e}\n")
        books = []
    for book in books:
        chapters = f"{book.chapters_fetched} / {book.chapters_found}"
        if book.chapters_hidden:
            chapters += f" ({book.chapters_hidden})"
        active = "\u2714" if book.fetch_active else "\u2718"
        comp = "\u2714" if book.complete else "\u2718"
        book_tree.insert("", "end", iid=book.id, values=(active, book.author, book.title, chapters, comp))
    for item_id in selected:
        if book_tree.exists(item_id):
            book_tree.selection_add(item_id)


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

    title_lbl = ttk.Label(info_frame, text=book.title, font=("", 11, "bold"))
    title_lbl.pack(anchor="w")
    wrap_labels.append(title_lbl)

    author_lbl = ttk.Label(info_frame, text=f"by {book.author}")
    author_lbl.pack(anchor="w", pady=(0, 4))
    wrap_labels.append(author_lbl)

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

    url_lbl = ttk.Label(info_frame, text=f"URL: {book.url}")
    url_lbl.pack(anchor="w", pady=(0, 4))
    wrap_labels.append(url_lbl)

    hidden_info = f" ({book.chapters_hidden} hidden)" if book.chapters_hidden else ""
    chapters_lbl = ttk.Label(info_frame, text=f"Chapters: {book.chapters_fetched} / {book.chapters_found}{hidden_info}")
    chapters_lbl.pack(anchor="w")
    wrap_labels.append(chapters_lbl)

    active_lbl = tk.Label(info_frame, text=f"{'\u2714' if book.fetch_active else '\u2718'} Fetch active",
                          fg="#2e7d32" if book.fetch_active else "#c62828", anchor="w")
    active_lbl.pack(anchor="w")
    wrap_labels.append(active_lbl)

    complete_lbl = tk.Label(info_frame, text=f"{'\u2714' if book.complete else '\u2718'} Complete",
                            fg="#2e7d32" if book.complete else "#c62828", anchor="w")
    complete_lbl.pack(anchor="w")
    wrap_labels.append(complete_lbl)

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
        book.modified_at = datetime.now(timezone.utc).isoformat()
        try:
            manager.update_book(book)
        except RuntimeError as e:
            with open("debug.log", "a") as f:
                f.write(f"do_get_list update_book error: {e}\n")
            messagebox.showerror("Error", f"Failed to save book data:\n{e}")
            return
        refresh_chapter_tree()
        if book_tree.exists(book.id):
            bch = f"{book.chapters_fetched} / {book.chapters_found}"
            if book.chapters_hidden:
                bch += f" ({book.chapters_hidden})"
            book_tree.item(book.id, values=(
                "\u2714" if book.fetch_active else "\u2718",
                book.author, book.title, bch,
                "\u2714" if book.complete else "\u2718",
            ))

    def refresh_chapter_tree():
        for item in chapter_tree.get_children():
            chapter_tree.delete(item)
        stored = chapters_manager.get_chapters(book.id)
        for i, ch in enumerate(stored):
            if not see_hidden and ch.hidden:
                continue
            tags = ("hidden",) if ch.hidden else ()
            chapter_tree.insert("", "end", iid=ch.url, values=(i + 1, ch.name, ch.date), tags=tags)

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
            if chapter_tree.exists(url):
                if new_hidden:
                    if see_hidden:
                        chapter_tree.item(url, tags=("hidden",))
                    else:
                        chapter_tree.delete(url)
                else:
                    chapter_tree.item(url, tags=())
        stored = chapters_manager.get_chapters(book.id)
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
        if book_tree.exists(book.id):
            bch = f"{book.chapters_fetched} / {book.chapters_found}"
            if book.chapters_hidden:
                bch += f" ({book.chapters_hidden})"
            book_tree.item(book.id, values=(
                "\u2714" if book.fetch_active else "\u2718",
                book.author, book.title, bch,
                "\u2714" if book.complete else "\u2718",
            ))
        for url in chapter_sel:
            if see_hidden and chapter_tree.exists(url):
                chapter_tree.selection_add(url)

    ttk.Button(btn_frame, text="Get list", command=do_get_list).pack(side="left", padx=2)
    ttk.Button(btn_frame, text="Fetch").pack(side="left", padx=2)
    ttk.Button(btn_frame, text="Update selected").pack(side="left", padx=2)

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
        refresh_chapter_tree()
        for url in selected:
            try:
                chapter_tree.selection_add(url)
            except Exception:
                pass

    ttk.Button(btn_frame, text="\u2191", command=do_move_up, width=3).pack(side="left", padx=1)
    ttk.Button(btn_frame, text="\u2193", command=do_move_down, width=3).pack(side="left", padx=1)
    ttk.Button(btn_frame, text="Hide", command=do_hide).pack(side="left", padx=2)

    chapter_tree = ttk.Treeview(detail_inner, columns=("num", "title", "date"), show="headings", height=8)
    chapter_tree.heading("num", text="#")
    chapter_tree.heading("title", text="Title")
    chapter_tree.heading("date", text="Date Posted")
    chapter_tree.column("num", width=40)
    chapter_tree.column("title", width=250)
    chapter_tree.column("date", width=120)
    chapter_tree.tag_configure("hidden", background="#e0e0e0")
    chapter_tree.grid(row=3, column=0, columnspan=2, sticky="nsew", pady=(4, 0))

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
    book = manager.get_book(selection[0])
    if book:
        open_add_book(edit_book=book)


root = tk.Tk()
root.title("RoyalRips")

win_width = int(settings["Window"].get("width", 900))
win_height = int(settings["Window"].get("height", 600))
split_pos = int(settings["Window"].get("split", 500))
root.geometry(f"{win_width}x{win_height}")

def on_close():
    geo = root.geometry()
    parts = geo.split("+")[0].split("x")
    settings["Window"]["width"] = parts[0]
    settings["Window"]["height"] = parts[1]
    try:
        pos = paned.sashpos(0)
        if pos > 50:
            settings["Window"]["split"] = str(pos)
    except Exception:
        pass
    settings["Window"]["delay"] = str(fetch_delay)
    save_settings(settings)
    root.destroy()

root.protocol("WM_DELETE_WINDOW", on_close)

menubar = tk.Menu(root)
root.config(menu=menubar)

books_menu = tk.Menu(menubar, tearoff=0)
books_menu.add_command(label="Add Book", command=open_add_book)
books_menu.add_command(label="Edit Book", command=open_edit_book)
menubar.add_cascade(label="Books", menu=books_menu)

chapters_menu = tk.Menu(menubar, tearoff=0)
menubar.add_cascade(label="Chapters", menu=chapters_menu)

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

chapters_menu.add_command(label="Delete all chapters", command=delete_all_chapters)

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

init_see_label = f"See hidden: {'\u2714' if see_hidden else '\u2718'}"
settings_menu.add_command(label=init_see_label, command=toggle_see_hidden)
settings_menu.add_command(label="Delay...", command=set_delay)

about_menu = tk.Menu(menubar, tearoff=0)
about_menu.add_command(label="GitHub", command=lambda: webbrowser.open("https://github.com/opheophe/RoyalRips"))
about_menu.add_command(label="Open Folder", command=lambda: os.startfile(Path(__file__).parent))
menubar.add_cascade(label="About", menu=about_menu)

paned = ttk.PanedWindow(root, orient="horizontal")
paned.pack(fill="both", expand=True, padx=4, pady=4)

book_frame = ttk.Frame(paned)
paned.add(book_frame, weight=1)

book_tree = ttk.Treeview(book_frame, columns=("active", "author", "title", "chapters", "complete"), show="headings")
book_tree.heading("active", text="\u2714")
book_tree.heading("author", text="Author")
book_tree.heading("title", text="Title")
book_tree.heading("chapters", text="Chapters")
book_tree.heading("complete", text="\u2714")
book_tree.column("active", width=28, minwidth=28, stretch=False, anchor="center")
book_tree.column("author", width=120)
book_tree.column("title", width=200)
book_tree.column("chapters", width=65, stretch=False)
book_tree.column("complete", width=28, minwidth=28, stretch=False, anchor="center")
book_tree.pack(fill="both", expand=True)
book_tree.bind("<<TreeviewSelect>>", on_book_select)

detail_frame = ttk.Frame(paned)
paned.add(detail_frame, weight=1)

detail_inner = ttk.Frame(detail_frame, padding=8)
detail_inner.pack(fill="both", expand=True)

root.after(100, lambda: paned.sashpos(0, split_pos))

def save_split(event=None):
    try:
        pos = paned.sashpos(0)
        if pos > 50:
            settings["Window"]["split"] = str(pos)
    except Exception:
        pass
detail_frame.bind("<Configure>", save_split, add="+")

refresh_book_list()

root.mainloop()
