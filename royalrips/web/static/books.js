"use strict";

const BOOKS_FILTER_KEY = "royalrips.books.filters";
const BOOKS_SORT_KEY = "royalrips.books.sort";

const booksState = {
  allBooks: [],
  books: [],
  statuses: [],
  badges: [],
  selectedId: null,
  jobId: null,
  stopJob: null,
  starting: false,
  loading: false,
  page: 1,
  pageSize: 100,
  sorts: [],
  pendingFilters: null,
};

async function initBooks() {
  restoreBooksState();
  const applyAndReset = () => {
    booksState.page = 1;
    saveBooksState();
    applyFiltersAndSort();
  };
  const search = qs("#search");
  search.addEventListener("input", debounce(applyAndReset, 250));
  qs("#filter-status").addEventListener("change", applyAndReset);
  qs("#filter-badge").addEventListener("change", applyAndReset);
  qs("#books-prev").addEventListener("click", () => changePage(-1));
  qs("#books-next").addEventListener("click", () => changePage(1));
  qs("#add-book").addEventListener("click", openAddBook);
  qs("#fetch-all").addEventListener("click", () => startFetch([]));
  qs("#job-cancel").addEventListener("click", cancelJob);

  bindSortHeaders(qs("#books-table"), () => booksState.sorts, (next) => {
    booksState.sorts = next;
    booksState.page = 1;
    saveBooksState();
  }, () => applyFiltersAndSort());
  renderSortHeaders(qs("#books-table"), booksState.sorts);

  try {
    const data = await getJSON("/api/settings");
    const size = Number(data && data.settings && data.settings.rows_per_page);
    if (Number.isFinite(size) && size > 0) booksState.pageSize = size;
  } catch (_) {
    /* keep the default page size */
  }

  loadBooks();
  resumeActiveJob(renderJob, finishJob, (job) => {
    booksState.jobId = job.id;
    qs("#fetch-all").disabled = true;
    qs("#job-panel").hidden = false;
  });
}

function restoreBooksState() {
  try {
    const rawFilters = JSON.parse(localStorage.getItem(BOOKS_FILTER_KEY) || "null");
    if (rawFilters && typeof rawFilters === "object") {
      booksState.pendingFilters = {
        search: String(rawFilters.search || ""),
        status: String(rawFilters.status || ""),
        badge: String(rawFilters.badge || ""),
      };
      qs("#search").value = booksState.pendingFilters.search;
    }
  } catch (_) {
    booksState.pendingFilters = null;
  }
  try {
    const rawSort = JSON.parse(localStorage.getItem(BOOKS_SORT_KEY) || "null");
    if (Array.isArray(rawSort)) {
      booksState.sorts = rawSort
        .filter((item) => item && item.key && (item.dir === "asc" || item.dir === "desc"))
        .map((item) => ({ key: item.key, dir: item.dir }));
    }
  } catch (_) {
    booksState.sorts = [];
  }
}

function saveBooksState() {
  try {
    localStorage.setItem(BOOKS_FILTER_KEY, JSON.stringify({
      search: qs("#search").value.trim(),
      status: qs("#filter-status").value,
      badge: qs("#filter-badge").value,
    }));
    localStorage.setItem(BOOKS_SORT_KEY, JSON.stringify(booksState.sorts));
  } catch (_) {
    /* persistence is best-effort */
  }
}

function pageCount() {
  return Math.max(1, Math.ceil(booksState.books.length / booksState.pageSize));
}

function pageBooks() {
  const start = (booksState.page - 1) * booksState.pageSize;
  return booksState.books.slice(start, start + booksState.pageSize);
}

function changePage(delta) {
  const next = Math.min(pageCount(), Math.max(1, booksState.page + delta));
  if (next === booksState.page) return;
  booksState.page = next;
  renderBooks();
}

async function loadBooks() {
  if (booksState.loading) return;
  booksState.loading = true;
  try {
    // Filtering and sorting are client-side so a multi-column sort survives
    // filter changes without another round trip.
    const data = await getJSON("/api/books");
    booksState.allBooks = data.books || [];
    booksState.statuses = data.statuses || [];
    booksState.badges = data.badges || [];
    populateFilters();
    applySavedFilters();
    applyFiltersAndSort();
  } catch (err) {
    showError(err);
  } finally {
    booksState.loading = false;
  }
}

function populateFilters() {
  const statusSelect = qs("#filter-status");
  const badgeSelect = qs("#filter-badge");
  if (statusSelect.dataset.ready !== "1") {
    statusSelect.appendChild(el("option", { value: "", text: "Any status" }));
    booksState.statuses.forEach((status) => statusSelect.appendChild(el("option", { value: status, text: status })));
    statusSelect.dataset.ready = "1";
  }
  if (badgeSelect.dataset.ready !== "1") {
    badgeSelect.appendChild(el("option", { value: "", text: "Any badge" }));
    booksState.badges.forEach((badge) => badgeSelect.appendChild(el("option", { value: badge, text: badge })));
    badgeSelect.dataset.ready = "1";
  }
}

function applySavedFilters() {
  const saved = booksState.pendingFilters;
  if (!saved) return;
  const statusSelect = qs("#filter-status");
  const badgeSelect = qs("#filter-badge");
  const status = Array.from(statusSelect.options).some((o) => o.value === saved.status) ? saved.status : "";
  const badge = Array.from(badgeSelect.options).some((o) => o.value === saved.badge) ? saved.badge : "";
  statusSelect.value = status;
  badgeSelect.value = badge;
  booksState.pendingFilters = null;
}

function bookSortValue(book, key) {
  if (key === "title") return (book.title || "").toLocaleLowerCase();
  if (key === "author") return (book.author || "").toLocaleLowerCase();
  if (key === "badge") return (book.badge || "").toLocaleLowerCase();
  if (key === "status") return (book.status || "").toLocaleLowerCase();
  if (key === "chapters") {
    return book.chapters_found ? (book.chapters_fetched / book.chapters_found) : -1;
  }
  if (key === "updated") return book.last_server_update || "";
  return "";
}

function matchesBookFilters(book) {
  const status = qs("#filter-status").value;
  const badge = qs("#filter-badge").value;
  if (status && book.status !== status) return false;
  if (badge && book.badge !== badge) return false;
  const needle = qs("#search").value.trim().toLocaleLowerCase();
  if (!needle) return true;
  const haystack = [
    book.title,
    book.author,
    book.badge,
    book.status,
    ...(book.tags || []),
  ].join(" ").toLocaleLowerCase();
  return haystack.includes(needle);
}

function applyFiltersAndSort() {
  const filtered = booksState.allBooks.filter(matchesBookFilters);
  const sorts = booksState.sorts;
  if (sorts.length) {
    filtered.sort((a, b) => {
      for (const sort of sorts) {
        const left = bookSortValue(a, sort.key);
        const right = bookSortValue(b, sort.key);
        if (left < right) return sort.dir === "desc" ? 1 : -1;
        if (left > right) return sort.dir === "desc" ? -1 : 1;
      }
      return 0;
    });
  }
  booksState.books = filtered;
  if (booksState.page > pageCount()) booksState.page = pageCount();
  if (booksState.selectedId && !booksState.books.some((b) => b.id === booksState.selectedId)) {
    booksState.selectedId = null;
  }
  renderSortHeaders(qs("#books-table"), booksState.sorts);
  renderBooks();
}

function coverThumb(book, large) {
  const wrap = el("div", { class: large ? "cover-large" : "cover-thumb" });
  if (book.has_cover) {
    wrap.appendChild(el("img", {
      src: book.cover_url || ("/api/books/" + encodeURIComponent(book.id) + "/cover"),
      alt: "",
      loading: "lazy",
    }));
  } else {
    wrap.classList.add("cover-empty");
    wrap.textContent = (book.title || "?").slice(0, 1).toUpperCase();
  }
  return wrap;
}

function renderBooks() {
  const body = qs("#books-body");
  body.innerHTML = "";
  const count = booksState.books.length;
  const pages = pageCount();
  const suffix = pages > 1 ? " · page " + booksState.page + "/" + pages : "";
  qs("#book-count").textContent = count + (count === 1 ? " book" : " books") + suffix;
  qs("#books-empty").hidden = count > 0;
  qs("#pager").hidden = count <= booksState.pageSize;
  qs("#page-label").textContent = "Page " + booksState.page + " of " + pages;
  qs("#books-prev").disabled = booksState.page <= 1;
  qs("#books-next").disabled = booksState.page >= pages;

  pageBooks().forEach((book) => {
    const row = el("tr", {
      "data-id": book.id,
      class: book.id === booksState.selectedId ? "selected" : "",
      tabindex: "0",
      title: book.title || book.url,
    });
    const titleCell = el("td", { class: "col-title" });
    const titleWrap = el("div", { class: "book-title-cell" });
    titleWrap.appendChild(coverThumb(book, false));
    const titleText = el("div", { class: "book-title-text" });
    titleText.appendChild(el("div", { class: "book-title", text: book.title || "(untitled)" }));
    if (book.tags && book.tags.length) {
      titleText.appendChild(el("div", { class: "book-tags", text: book.tags.slice(0, 4).join(", ") }));
    }
    titleWrap.appendChild(titleText);
    titleCell.appendChild(titleWrap);

    const badge = book.badge
      ? badgePill(book.badge)
      : el("span", { class: "muted", text: "—" });
    const progress = book.chapters_found
      ? book.chapters_fetched + " / " + book.chapters_found
      : "—";

    row.appendChild(titleCell);
    row.appendChild(el("td", { text: book.author || "—" }));
    row.appendChild(el("td", {}, [badge]));
    row.appendChild(el("td", {}, [statusPill(book.status)]));
    row.appendChild(el("td", { class: "num", text: progress }));
    row.appendChild(el("td", { class: "nowrap", text: fmtDate(book.last_server_update) }));

    row.addEventListener("click", () => selectBook(book.id));
    row.addEventListener("dblclick", () => {
      window.location.href = "/chapters?book=" + encodeURIComponent(book.id);
    });
    row.addEventListener("keydown", (event) => {
      if (event.key === "Enter") selectBook(book.id);
    });
    body.appendChild(row);
  });

  renderDetail();
}

function selectBook(id) {
  booksState.selectedId = id;
  qsa("#books-body tr").forEach((row) => {
    row.classList.toggle("selected", row.dataset.id === id);
  });
  renderDetail();
}

function currentBook() {
  return booksState.books.find((book) => book.id === booksState.selectedId) || null;
}

function renderDetail() {
  const host = qs("#book-detail");
  host.innerHTML = "";
  const book = currentBook();
  if (!book) {
    host.appendChild(el("div", { class: "empty-state" }, [
      el("p", { text: "Select a book to see details and actions." }),
    ]));
    return;
  }

  const head = el("div", { class: "detail-head" });
  head.appendChild(coverThumb(book, true));
  const meta = el("div", { class: "detail-meta" });
  meta.appendChild(el("h2", { class: "detail-title", text: book.title || "(untitled)" }));
  meta.appendChild(el("p", { class: "muted", text: book.author || "Unknown author" }));
  const pills = el("div", { class: "detail-pills" });
  pills.appendChild(statusPill(book.status));
  if (book.badge) pills.appendChild(badgePill(book.badge));
  meta.appendChild(pills);
  if (book.tags && book.tags.length) {
    meta.appendChild(el("p", { class: "book-tags detail-tags", text: book.tags.join(", ") }));
  }
  head.appendChild(meta);

  const stats = el("div", { class: "detail-stats" });
  stats.appendChild(stat("Chapters fetched", book.chapters_fetched));
  stats.appendChild(stat("Chapters found", book.chapters_found));
  stats.appendChild(stat("Hidden", book.chapters_hidden));
  stats.appendChild(stat("Last update", fmtDate(book.last_server_update)));

  const actions = el("div", { class: "detail-actions" });
  actions.appendChild(actionGroup([
    button("Open chapters", "primary", () => {
      window.location.href = "/chapters?book=" + encodeURIComponent(book.id);
    }),
    button("Check & fetch", "btn-run", () => startFetch([book.id])),
  ]));
  actions.appendChild(actionGroup([
    button("Open Reader", "", () => {
      window.location.href = "/reader?book=" + encodeURIComponent(book.id);
    }),
    el("a", {
      class: "btn",
      href: book.url,
      target: "_blank",
      rel: "noopener",
      text: "Open on Royal Road",
    }),
  ]));
  actions.appendChild(actionGroup([
    button("Edit", "", () => openEditBook(book)),
    button("Refresh info", "", () => refreshInfo(book)),
    button("Clone", "", () => cloneBook(book)),
  ]));
  actions.appendChild(actionGroup([
    button("Rebuild EPUB", "", () => rebuildEpub(book)),
    el("a", {
      class: "btn",
      href: "/api/books/" + encodeURIComponent(book.id) + "/epub",
      text: "Download EPUB",
    }),
  ]));
  actions.appendChild(actionGroup([
    button("Cycle status", "", () => cycleStatus(book)),
    button("Delete", "btn-danger", () => deleteBook(book)),
  ]));

  host.appendChild(head);
  host.appendChild(stats);
  host.appendChild(actions);
  const url = el("p", { class: "detail-url" });
  url.appendChild(el("a", { href: book.url, target: "_blank", rel: "noopener", text: book.url }));
  host.appendChild(url);
}

function stat(label, value) {
  const box = el("div", { class: "stat" });
  box.appendChild(el("span", { class: "stat-label", text: label }));
  box.appendChild(el("span", { class: "stat-value", text: String(value === null || value === undefined ? "—" : value) }));
  return box;
}

function button(label, className, onClick) {
  const node = el("button", { type: "button", class: className || "", text: label });
  node.addEventListener("click", onClick);
  return node;
}

function actionGroup(items) {
  const group = el("div", { class: "detail-group" });
  items.forEach((item) => group.appendChild(item));
  return group;
}

function field(label, input, className) {
  return el("label", { class: "field" + (className ? " " + className : "") }, [
    el("span", { text: label }),
    input,
  ]);
}

function badgeSelect(value, allowEmpty) {
  const select = el("select");
  if (allowEmpty) select.appendChild(el("option", { value: "", text: "—" }));
  booksState.badges.forEach((badge) => {
    select.appendChild(el("option", { value: badge, text: badge }));
  });
  select.value = value || "";
  return select;
}

function statusSelect(value) {
  const select = el("select");
  booksState.statuses.forEach((status) => {
    select.appendChild(el("option", { value: status, text: status }));
  });
  select.value = value || "Active";
  return select;
}

function setSelectValue(select, value) {
  if (!select || value === null || value === undefined || value === "") {
    if (select) select.value = "";
    return;
  }
  if (!Array.from(select.options).some((option) => option.value === value)) {
    select.appendChild(el("option", { value: value, text: value }));
  }
  select.value = value;
}

function fetchInfoButton(urlInput, fill) {
  const button = el("button", { type: "button", class: "btn", text: "Fetch info" });
  button.addEventListener("click", async () => {
    const url = urlInput.value.trim();
    if (!/^https?:\/\//i.test(url)) {
      toast("warning", "Need a URL", "Enter a full http(s) Royal Road URL first.");
      urlInput.focus();
      return;
    }
    setBusy(button, true, "Fetching…");
    try {
      const data = await sendJSON("/api/books/fetch-info", "POST", { url: url });
      const info = data.info || {};
      fill(info);
      toast("success", "Info fetched", info.title || url);
    } catch (err) {
      showError(err);
    } finally {
      setBusy(button, false);
    }
  });
  return button;
}

function openAddBook() {
  const url = el("input", { type: "text", placeholder: "https://www.royalroad.com/fiction/…" });
  const title = el("input", { type: "text", placeholder: "Fetched automatically" });
  const author = el("input", { type: "text", placeholder: "Fetched automatically" });
  const tags = el("input", { type: "text", placeholder: "Comma separated" });
  const status = statusSelect("Active");
  const badge = badgeSelect("", true);
  const fetchInfo = el("input", { type: "checkbox" });
  fetchInfo.checked = true;

  const form = el("div", { class: "modal-form" });
  const urlField = field("Royal Road URL", url);
  urlField.classList.add("grow");
  const urlRow = el("div", { class: "field-with-btn" });
  urlRow.appendChild(urlField);
  urlRow.appendChild(fetchInfoButton(url, (info) => {
    if (info.title) title.value = info.title;
    if (info.author) author.value = info.author;
    if (info.tags) tags.value = (info.tags || []).join(", ");
    if (info.badge) setSelectValue(badge, info.badge);
  }));
  form.appendChild(urlRow);
  const fetchRow = el("label", { class: "check-row" });
  fetchRow.appendChild(fetchInfo);
  fetchRow.appendChild(el("span", { text: "Fetch title, author, tags, badge and cover now" }));
  form.appendChild(fetchRow);
  form.appendChild(el("div", { class: "form-grid" }, [
    field("Title", title),
    field("Author", author),
    field("Status", status),
    field("Badge", badge),
  ]));
  form.appendChild(field("Tags", tags));

  const handle = openModal({
    title: "Add book",
    body: form,
    actions: [
      { label: "Cancel" },
      {
        label: "Add book",
        class: "primary",
        onClick: async (dialog, actionButton) => {
          const value = url.value.trim();
          if (!/^https?:\/\//i.test(value)) {
            toast("warning", "Book not added", "Enter a full http(s) Royal Road URL.");
            url.focus();
            return false;
          }
          setBusy(actionButton, true, "Adding…");
          try {
            const data = await sendJSON("/api/books", "POST", {
              url: value,
              title: title.value.trim(),
              author: author.value.trim(),
              tags: tags.value,
              status: status.value,
              badge: badge.value,
              fetch_info: fetchInfo.checked,
            });
            toast("success", "Book added", data.book.title || value);
            if (data.warning) toast("warning", "Added without info", data.warning);
            dialog.close();
            await loadBooks();
            selectBook(data.book.id);
            return false;
          } catch (err) {
            showError(err);
            setBusy(actionButton, false);
            return false;
          }
        },
      },
    ],
  });
  if (handle) url.focus();
}

function openEditBook(book) {
  const url = el("input", { type: "text" });
  url.value = book.url || "";
  const title = el("input", { type: "text" });
  title.value = book.title || "";
  const author = el("input", { type: "text" });
  author.value = book.author || "";
  const tags = el("input", { type: "text" });
  tags.value = (book.tags || []).join(", ");
  const status = statusSelect(book.status);
  const badge = badgeSelect(book.badge, true);

  const form = el("div", { class: "modal-form" });
  const urlField = field("Royal Road URL", url);
  urlField.classList.add("grow");
  const urlRow = el("div", { class: "field-with-btn" });
  urlRow.appendChild(urlField);
  urlRow.appendChild(fetchInfoButton(url, (info) => {
    if (info.title) title.value = info.title;
    if (info.author) author.value = info.author;
    if (info.tags) tags.value = (info.tags || []).join(", ");
    if (info.badge) setSelectValue(badge, info.badge);
  }));
  form.appendChild(urlRow);
  form.appendChild(el("div", { class: "form-grid" }, [
    field("Title", title),
    field("Author", author),
    field("Status", status),
    field("Badge", badge),
  ]));
  form.appendChild(field("Tags", tags));

  const coverRow = el("div", { class: "cover-edit-row" });
  const coverImg = el("img", { class: "cover-edit-thumb", alt: "" });
  const coverNote = el("span", { class: "muted", text: "No cover saved." });
  if (book.has_cover) {
    coverImg.src = "/api/books/" + encodeURIComponent(book.id) + "/cover?v=" + Date.now();
    coverRow.appendChild(coverImg);
  } else {
    coverRow.appendChild(coverNote);
  }
  const fetchCoverBtn = el("button", { type: "button", class: "btn btn-edit", text: "Fetch cover" });
  fetchCoverBtn.addEventListener("click", async () => {
    setBusy(fetchCoverBtn, true, "Fetching…");
    try {
      await sendJSON("/api/books/" + encodeURIComponent(book.id) + "/cover", "POST", {});
      toast("success", "Cover saved", "The cover image was downloaded.");
      coverNote.remove();
      coverImg.src = "/api/books/" + encodeURIComponent(book.id) + "/cover?v=" + Date.now();
      if (!coverImg.parentNode) coverRow.prepend(coverImg);
      await loadBooks();
    } catch (err) {
      showError(err);
    } finally {
      setBusy(fetchCoverBtn, false);
    }
  });
  const uploadInput = el("input", { type: "file", accept: "image/*" });
  uploadInput.hidden = true;
  const uploadBtn = el("button", { type: "button", class: "btn btn-edit", text: "Upload image" });
  uploadBtn.addEventListener("click", () => uploadInput.click());
  uploadInput.addEventListener("change", async () => {
    const file = uploadInput.files && uploadInput.files[0];
    if (!file) return;
    setBusy(uploadBtn, true, "Uploading…");
    try {
      const form = new FormData();
      form.append("file", file);
      await requestJSON("/api/books/" + encodeURIComponent(book.id) + "/cover/upload", { method: "POST", body: form });
      toast("success", "Cover uploaded", file.name);
      coverNote.remove();
      coverImg.src = "/api/books/" + encodeURIComponent(book.id) + "/cover?v=" + Date.now();
      if (!coverImg.parentNode) coverRow.prepend(coverImg);
      await loadBooks();
    } catch (err) {
      showError(err);
    } finally {
      setBusy(uploadBtn, false);
      uploadInput.value = "";
    }
  });
  coverRow.appendChild(uploadBtn);
  coverRow.appendChild(uploadInput);
  coverRow.appendChild(fetchCoverBtn);
  form.appendChild(coverRow);

  openModal({
    title: "Edit book",
    body: form,
    actions: [
      { label: "Cancel" },
      {
        label: "Save",
        class: "primary",
        onClick: async (dialog, actionButton) => {
          setBusy(actionButton, true, "Saving…");
          try {
            await sendJSON("/api/books/" + encodeURIComponent(book.id), "PUT", {
              url: url.value.trim(),
              title: title.value.trim(),
              author: author.value.trim(),
              tags: tags.value,
              status: status.value,
              badge: badge.value,
            });
            toast("success", "Book saved", title.value.trim() || book.title);
            dialog.close();
            await loadBooks();
            return false;
          } catch (err) {
            showError(err);
            setBusy(actionButton, false);
            return false;
          }
        },
      },
    ],
  });
}

async function refreshInfo(book) {
  toast("info", "Refreshing", book.title || book.url);
  try {
    const data = await sendJSON("/api/books/" + encodeURIComponent(book.id) + "/refresh-info", "POST", {});
    toast("success", "Book info updated", data.book.title || book.title);
    await loadBooks();
  } catch (err) {
    if (err.status === 410 && err.data && err.data.notification) {
      showEvent(err.data, "warning", "Book deleted", "Royal Road returned 404. The book is marked Deleted.");
      await loadBooks();
      return;
    }
    if (/410/.test(String(err.message))) {
      toast("warning", "Book deleted", "Royal Road returned 404. The book is marked Deleted.");
      await loadBooks();
      return;
    }
    showError(err);
  }
}

async function cycleStatus(book) {
  try {
    const data = await sendJSON("/api/books/" + encodeURIComponent(book.id) + "/status", "POST", {});
    toast("info", "Status changed", (data.book.title || book.title) + " is now " + data.book.status + ".");
    await loadBooks();
  } catch (err) {
    showError(err);
  }
}

async function rebuildEpub(book) {
  toast("info", "Rebuilding EPUB", book.title || book.url);
  try {
    const data = await sendJSON("/api/books/" + encodeURIComponent(book.id) + "/epub", "POST", {});
    toast("success", "EPUB rebuilt", data.name);
    await loadBooks();
  } catch (err) {
    showError(err);
  }
}

async function cloneBook(book) {
  const ok = await confirmDialog(
    "Clone book",
    "Create a copy of " + (book.title || "this book") + " and its chapter files?",
    { confirmLabel: "Clone" },
  );
  if (!ok) return;
  try {
    const data = await sendJSON("/api/books/" + encodeURIComponent(book.id) + "/clone", "POST", {});
    toast("success", "Book cloned", data.book.title || book.title);
    await loadBooks();
    selectBook(data.book.id);
  } catch (err) {
    showError(err);
  }
}

async function deleteBook(book) {
  const ok = await confirmDialog(
    "Delete book permanently",
    "Delete " + (book.title || "this book") +
      " and every chapter file, image and EPUB on disk? This cannot be undone.",
    { confirmLabel: "Delete permanently", danger: true },
  );
  if (!ok) return;
  try {
    const data = await requestJSON("/api/books/" + encodeURIComponent(book.id), { method: "DELETE" });
    showEvent(data, "success", "Book deleted", book.title || book.url);
    booksState.selectedId = null;
    await loadBooks();
  } catch (err) {
    showError(err);
  }
}

async function startFetch(bookIds) {
  if (booksState.starting || booksState.jobId) return;
  booksState.starting = true;
  qs("#fetch-all").disabled = true;
  try {
    const data = await sendJSON("/api/fetch", "POST", { book_ids: bookIds || [] });
    toast("info", "Check and fetch started", bookIds && bookIds.length ? "One book queued." : "All active books queued.");
    startJob(data.job);
  } catch (err) {
    qs("#fetch-all").disabled = false;
    showError(err);
  } finally {
    booksState.starting = false;
  }
}

function startJob(job) {
  if (!job) return;
  booksState.jobId = job.id;
  if (booksState.stopJob) booksState.stopJob();
  const panel = qs("#job-panel");
  panel.hidden = false;
  qs("#fetch-all").disabled = true;
  booksState.stopJob = pollJob(job.id, {
    onUpdate: renderJob,
    onDone: finishJob,
    onError: (err) => {
      panel.hidden = true;
      qs("#fetch-all").disabled = false;
      showError(err);
    },
  });
}

function renderJob(job) {
  if (!job) return;
  const panel = qs("#job-panel");
  panel.hidden = false;
  const percent = jobPercent(job);
  qs("#job-fill").style.width = percent + "%";
  qs("#job-percent").textContent = percent + "%";
  qs("#job-label").textContent = job.kind === "fetch" ? "Checking and fetching books" : "Fetching chapters";
  const detail = jobSummary(job);
  qs("#job-detail").textContent = detail + (job.eta_seconds ? " · " + fmtEta(job.eta_seconds) : "");
  qs("#job-cancel").hidden = job.status !== "running";
}

function finishJob(job) {
  qs("#fetch-all").disabled = false;
  qs("#job-cancel").hidden = true;
  booksState.stopJob = null;
  booksState.jobId = null;
  // The server publishes exactly one notification for a finished job; the
  // in-page toast is not repeated here so the bell/toast path owns the result.
  if (!job) return;
  const panel = qs("#job-panel");
  window.setTimeout(() => { panel.hidden = true; }, 3500);
  loadBooks();
}

async function cancelJob() {
  if (!booksState.jobId) return;
  try {
    await sendJSON("/api/jobs/" + encodeURIComponent(booksState.jobId) + "/cancel", "POST", {});
  } catch (err) {
    showError(err);
  }
}

document.addEventListener("DOMContentLoaded", initBooks);
