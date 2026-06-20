import os
import webbrowser
import configparser
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from pathlib import Path
from Books import BooksManager, Book, fetch_book_info, fetch_cover_image

manager = BooksManager()

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

SETTINGS_FILE = Path(__file__).parent / "Settings.ini"

def load_settings():
    config = configparser.ConfigParser()
    config.read_dict({"Window": {"width": "900", "height": "600", "split": "500"}})
    if SETTINGS_FILE.exists():
        config.read(SETTINGS_FILE)
    return config

def save_settings(config):
    with open(SETTINGS_FILE, "w") as f:
        config.write(f)

settings = load_settings()


def open_add_book():
    win = tk.Toplevel(root)
    win.title("Add Book")
    win.resizable(False, False)
    win.transient(root)
    win.grab_set()

    frame = ttk.Frame(win, padding=8)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(1, weight=1)

    cover_data = {"path": None, "raw_bytes": None}

    cover_frame = ttk.Frame(frame, width=120, height=160, relief="solid", borderwidth=1)
    cover_frame.grid(row=0, column=0, rowspan=6, padx=(0, 8), pady=(0, 4), sticky="n")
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

    cover_label.bind("<Button-1>", lambda e: set_cover_from_file())

    url_var = tk.StringVar()
    title_var = tk.StringVar()
    author_var = tk.StringVar()
    tags_var = tk.StringVar()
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
        if url_var.get().strip():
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
            book = Book(url=url, title=title, author=author, tags=tags,
                        has_cover=cover_data["raw_bytes"] is not None)
            manager.add_book(book)
            if cover_data["raw_bytes"]:
                manager.save_cover(book.id, cover_data["raw_bytes"])
            win.destroy()
            refresh_book_list()
        except Exception as e:
            messagebox.showerror("Error", f"Could not save book:\n{e}", parent=win)

    btn_frame = ttk.Frame(frame)
    btn_frame.grid(row=5, column=1, columnspan=2, pady=(6, 0))
    ttk.Button(btn_frame, text="Save", command=save).pack(side="left", padx=4)
    ttk.Button(btn_frame, text="Cancel", command=win.destroy).pack(side="left", padx=4)


def refresh_book_list():
    for item in book_tree.get_children():
        book_tree.delete(item)
    for book in manager.all_books():
        chapters = f"{book.chapters_fetched} / {book.chapters_found}"
        active = "\u2611" if book.fetch_active else "\u2610"
        book_tree.insert("", "end", iid=book.id, values=(book.author, book.title, chapters, active))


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
        for lbl in wrap_labels:
            lbl.configure(wraplength=max(w - 10, 100))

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

    chapters_lbl = ttk.Label(info_frame, text=f"Chapters: {book.chapters_fetched} / {book.chapters_found}")
    chapters_lbl.pack(anchor="w")
    wrap_labels.append(chapters_lbl)

    active_lbl = ttk.Label(info_frame, text=f"Fetch active: {'Yes' if book.fetch_active else 'No'}")
    active_lbl.pack(anchor="w")
    wrap_labels.append(active_lbl)

    root.after(10, lambda: set_wraplength(detail_inner.winfo_width() - 160))
    detail_inner.bind("<Configure>", lambda e: set_wraplength(e.width - 160), add="+")

    if not cover_img:
        placeholder = ttk.Label(detail_inner, text="No Cover", anchor="center", relief="solid", borderwidth=1, width=20)
        placeholder.grid(row=0, column=0, padx=(0, 10), pady=4, sticky="n")

    sep = ttk.Separator(detail_inner, orient="horizontal")
    sep.grid(row=1, column=0, columnspan=2, sticky="ew", pady=8)

    ttk.Label(detail_inner, text="Chapters", font=("", 10, "bold")).grid(row=2, column=0, columnspan=2, sticky="w")

    chapter_tree = ttk.Treeview(detail_inner, columns=("num", "title", "date"), show="headings", height=8)
    chapter_tree.heading("num", text="#")
    chapter_tree.heading("title", text="Title")
    chapter_tree.heading("date", text="Date Posted")
    chapter_tree.column("num", width=40)
    chapter_tree.column("title", width=250)
    chapter_tree.column("date", width=120)
    chapter_tree.grid(row=3, column=0, columnspan=2, sticky="nsew", pady=(4, 0))


def on_book_select(event):
    selection = book_tree.selection()
    if not selection:
        show_book_detail(None)
        return
    book_id = selection[0]
    book = manager.get_book(book_id)
    show_book_detail(book)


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
    save_settings(settings)
    root.destroy()

root.protocol("WM_DELETE_WINDOW", on_close)

menubar = tk.Menu(root)
root.config(menu=menubar)

books_menu = tk.Menu(menubar, tearoff=0)
books_menu.add_command(label="Add Book", command=open_add_book)
menubar.add_cascade(label="Books", menu=books_menu)

about_menu = tk.Menu(menubar, tearoff=0)
about_menu.add_command(label="GitHub", command=lambda: webbrowser.open("https://github.com/opheophe/RoyalRips"))
about_menu.add_command(label="Open Folder", command=lambda: os.startfile(Path(__file__).parent))
menubar.add_cascade(label="About", menu=about_menu)

paned = ttk.PanedWindow(root, orient="horizontal")
paned.pack(fill="both", expand=True, padx=4, pady=4)

book_frame = ttk.Frame(paned)
paned.add(book_frame, weight=1)

book_tree = ttk.Treeview(book_frame, columns=("author", "title", "chapters", "active"), show="headings")
book_tree.heading("author", text="Author")
book_tree.heading("title", text="Title")
book_tree.heading("chapters", text="Chapters")
book_tree.heading("active", text="Fetch")
book_tree.column("author", width=120)
book_tree.column("title", width=200)
book_tree.column("chapters", width=80)
book_tree.column("active", width=50)
book_tree.pack(fill="both", expand=True)
book_tree.bind("<<TreeviewSelect>>", on_book_select)

detail_frame = ttk.Frame(paned)
paned.add(detail_frame, weight=1)

detail_inner = ttk.Frame(detail_frame, padding=8)
detail_inner.pack(fill="both", expand=True)

root.after(100, lambda: paned.sashpos(0, split_pos))

def save_split(event=None):
    try:
        settings["Window"]["split"] = str(paned.sashpos(0))
    except Exception:
        pass
detail_frame.bind("<Configure>", save_split, add="+")

refresh_book_list()

root.mainloop()
