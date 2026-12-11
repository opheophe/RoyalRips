"use strict";

const CHAPTERS_SEARCH_KEY = "royalrips.chapters.search";
const CHAPTERS_SORT_KEY = "royalrips.chapters.sort";

const chaptersState = {
  bookId: "",
  book: null,
  chapters: [],
  books: [],
  selected: new Set(),
  jobId: null,
  stopJob: null,
  starting: false,
  showHidden: true,
  showPreview: true,
  sorts: [],
};

async function initChapters() {
  qs("#book-picker").addEventListener("change", (event) => {
    const id = event.target.value;
    if (!id) {
      chaptersState.bookId = "";
      chaptersState.book = null;
      chaptersState.chapters = [];
      chaptersState.selected.clear();
      renderBook();
      renderChapters();
      updateUrl("");
      return;
    }
    loadBook(id);
  });
  try {
    const savedSearch = localStorage.getItem(CHAPTERS_SEARCH_KEY);
    if (savedSearch) qs("#chapter-search").value = savedSearch;
  } catch (_) {}
  qs("#chapter-search").addEventListener("input", (event) => {
    try { localStorage.setItem(CHAPTERS_SEARCH_KEY, event.target.value); } catch (_) {}
    renderChapters();
  });
  try {
    const rawSort = JSON.parse(localStorage.getItem(CHAPTERS_SORT_KEY) || "null");
    if (Array.isArray(rawSort)) {
      chaptersState.sorts = rawSort
        .filter((item) => item && item.key && (item.dir === "asc" || item.dir === "desc"))
        .map((item) => ({ key: item.key, dir: item.dir }));
    }
  } catch (_) {
    chaptersState.sorts = [];
  }
  bindSortHeaders(qs("#chapters-table"), () => chaptersState.sorts, (next) => {
    chaptersState.sorts = next;
    try { localStorage.setItem(CHAPTERS_SORT_KEY, JSON.stringify(next)); } catch (_) {}
  }, () => renderChapters());
  renderSortHeaders(qs("#chapters-table"), chaptersState.sorts);
  qs("#show-hidden").addEventListener("change", (event) => {
    chaptersState.showHidden = event.target.checked;
    try { localStorage.setItem("royalrips.showHidden", event.target.checked ? "1" : "0"); } catch (_) {}
    renderChapters();
  });
  qs("#check-all").addEventListener("change", (event) => {
    if (event.target.checked) {
      visibleChapters().forEach((ch) => chaptersState.selected.add(ch.url));
    } else {
      chaptersState.selected.clear();
    }
    renderChapters();
  });
  qs("#select-all").addEventListener("click", () => {
    visibleChapters().forEach((ch) => chaptersState.selected.add(ch.url));
    renderChapters();
  });
  qs("#select-none").addEventListener("click", () => {
    chaptersState.selected.clear();
    renderChapters();
  });
  qs("#refresh-list").addEventListener("click", refreshList);
  qs("#fetch-missing").addEventListener("click", () => fetchChapters(false));
  qs("#fetch-selected").addEventListener("click", () => fetchChapters(true));
  qs("#hide-selected").addEventListener("click", () => setHidden(true));
  qs("#unhide-selected").addEventListener("click", () => setHidden(false));
  qs("#rename-selected").addEventListener("click", renameSelected);
  qs("#apply-tag").addEventListener("click", applyTag);
  qs("#delete-selected").addEventListener("click", deleteSelected);
  qs("#move-up").addEventListener("click", () => moveSelected(-1));
  qs("#move-down").addEventListener("click", () => moveSelected(1));
  qs("#job-cancel").addEventListener("click", cancelJob);

  let storedHidden = null;
  try {
    storedHidden = localStorage.getItem("royalrips.showHidden");
  } catch (_) {}
  try {
    const data = await getJSON("/api/settings");
    const settings = (data && data.settings) || {};
    chaptersState.showPreview = settings.show_preview !== false;
    if (storedHidden === null) chaptersState.showHidden = settings.see_hidden !== false;
  } catch (_) {
    /* keep the defaults when the settings request fails */
  }
  if (storedHidden === "0") chaptersState.showHidden = false;
  if (storedHidden === "1") chaptersState.showHidden = true;
  qs("#show-hidden").checked = chaptersState.showHidden;

  loadBookList();
}

async function loadBookList() {
  try {
    const data = await getJSON("/api/books?sort=author");
    chaptersState.books = data.books || [];
    const picker = qs("#book-picker");
    picker.innerHTML = "";
    if (!chaptersState.books.length) {
      picker.appendChild(el("option", { value: "", text: "No books in the library" }));
      picker.disabled = true;
      qs("#chapter-empty").hidden = false;
      qs("#chapter-empty").querySelector("p").textContent = "Add a book on the Books tab first.";
      return;
    }
    picker.appendChild(el("option", { value: "", text: "Choose a book…" }));
    chaptersState.books.forEach((book) => {
      picker.appendChild(el("option", {
        value: book.id,
        text: (book.author ? book.author + " — " : "") + (book.title || book.url),
      }));
    });

    const params = new URLSearchParams(window.location.search);
    let wanted = params.get("book") || "";
    if (!wanted) {
      try { wanted = localStorage.getItem("royalrips.lastBook") || ""; } catch (_) {}
    }
    if (!wanted || !chaptersState.books.some((book) => book.id === wanted)) {
      wanted = chaptersState.books[0].id;
    }
    picker.value = wanted;
    await loadBook(wanted);
    resumeActiveJob(renderJob, finishJob, (job) => {
      chaptersState.jobId = job.id;
      qs("#job-panel").hidden = false;
    });
  } catch (err) {
    showError(err);
  }
}

function updateUrl(id) {
  const url = new URL(window.location.href);
  if (id) url.searchParams.set("book", id);
  else url.searchParams.delete("book");
  window.history.replaceState({}, "", url.toString());
}

async function loadBook(id) {
  chaptersState.bookId = id;
  updateUrl(id);
  try { localStorage.setItem("royalrips.lastBook", id); } catch (_) {}
  qs("#chapter-empty").hidden = true;
  qs("#chapter-view").hidden = false;
  try {
    const data = await getJSON("/api/books/" + encodeURIComponent(id) + "/chapters");
    chaptersState.book = data.book;
    chaptersState.chapters = data.book.chapters || [];
    chaptersState.selected.clear();
    const picker = qs("#book-picker");
    if (picker.value !== id) picker.value = id;
    renderBook();
    renderChapters();
  } catch (err) {
    showError(err);
  }
}

function bookCover(book, large) {
  const wrap = el("div", { class: large ? "cover-large" : "cover-thumb" });
  if (book.has_cover) {
    wrap.appendChild(el("img", { src: book.cover_url, alt: "", loading: "lazy" }));
  } else {
    wrap.classList.add("cover-empty");
    wrap.textContent = (book.title || "?").slice(0, 1).toUpperCase();
  }
  return wrap;
}

function renderBook() {
  const host = qs("#chapter-book");
  host.innerHTML = "";
  const book = chaptersState.book;
  if (!book) {
    qs("#chapter-view").hidden = true;
    qs("#chapter-empty").hidden = false;
    return;
  }
  qs("#chapter-view").hidden = false;
  qs("#chapter-empty").hidden = true;

  const header = el("div", { class: "book-header" });
  const coverCol = el("div", { class: "book-header-cover" });
  coverCol.appendChild(bookCover(book, true));
  header.appendChild(coverCol);

  const bodyCol = el("div", { class: "book-header-body" });
  const meta = el("div", { class: "book-header-meta" });
  meta.appendChild(el("h2", { class: "detail-title", text: book.title || "(untitled)" }));
  meta.appendChild(el("p", { class: "muted", text: book.author || "Unknown author" }));
  const pills = el("div", { class: "detail-pills" });
  pills.appendChild(statusPill(book.status));
  if (book.badge) pills.appendChild(badgePill(book.badge));
  meta.appendChild(pills);
  if (book.tags && book.tags.length) {
    meta.appendChild(el("p", { class: "book-tags detail-tags", text: book.tags.join(", ") }));
  }
  bodyCol.appendChild(meta);

  const actions = el("div", { class: "detail-actions" });
  const rebuild = el("button", { type: "button", class: "primary", text: "Rebuild EPUB" });
  rebuild.addEventListener("click", () => rebuildEpub(book));
  actions.appendChild(rebuild);
  actions.appendChild(el("a", {
    class: "btn",
    href: "/api/books/" + encodeURIComponent(book.id) + "/epub",
    text: "Download EPUB",
  }));
  actions.appendChild(el("a", {
    class: "btn",
    href: "/editor?book=" + encodeURIComponent(book.id),
    text: "Open editor",
  }));
  actions.appendChild(el("a", {
    class: "btn ghost detail-back",
    href: "/books",
    text: "Back to books",
  }));
  bodyCol.appendChild(actions);

  const stats = el("div", { class: "detail-stats compact" });
  stats.appendChild(stat("Fetched", book.chapters_fetched));
  stats.appendChild(stat("Found", book.chapters_found));
  stats.appendChild(stat("Hidden", book.chapters_hidden));
  stats.appendChild(stat("Last update", fmtDate(book.last_server_update)));
  bodyCol.appendChild(stats);

  header.appendChild(bodyCol);
  host.appendChild(header);
}

function stat(label, value) {
  const box = el("div", { class: "stat" });
  box.appendChild(el("span", { class: "stat-label", text: label }));
  box.appendChild(el("span", { class: "stat-value", text: String(value === null || value === undefined ? "—" : value) }));
  return box;
}

function chapterSortValue(ch, key) {
  if (key === "index") return chaptersState.chapters.indexOf(ch) + 1;
  if (key === "name") return (ch.name || "").toLocaleLowerCase();
  if (key === "date") return ch.date || "";
  if (key === "state") return chapterState(ch).label.toLocaleLowerCase();
  if (key === "tag") return (ch.tag || "").toLocaleLowerCase();
  return "";
}

function visibleChapters() {
  const needle = qs("#chapter-search").value.trim().toLocaleLowerCase();
  const rows = chaptersState.chapters.filter((ch) => {
    if (!chaptersState.showHidden && ch.hidden) return false;
    if (!needle) return true;
    return (ch.name || "").toLocaleLowerCase().includes(needle) ||
      (ch.tag || "").toLocaleLowerCase().includes(needle);
  });
  if (chaptersState.sorts.length) {
    rows.sort((a, b) => {
      for (const sort of chaptersState.sorts) {
        const left = chapterSortValue(a, sort.key);
        const right = chapterSortValue(b, sort.key);
        if (left < right) return sort.dir === "desc" ? 1 : -1;
        if (left > right) return sort.dir === "desc" ? -1 : 1;
      }
      return 0;
    });
  }
  return rows;
}

function chapterState(ch) {
  if (ch.hidden) return { label: "Hidden", className: "state-hidden" };
  if (ch.fetched || ch.has_html) return { label: "Fetched", className: "state-fetched" };
  return { label: "Missing", className: "state-missing" };
}

function renderChapters() {
  const body = qs("#chapters-body");
  body.innerHTML = "";
  const rows = visibleChapters();
  qs("#chapter-count").textContent = rows.length + " shown / " + chaptersState.chapters.length + " total";
  qs("#chapters-empty").hidden = rows.length > 0;
  const checkAll = qs("#check-all");
  const selectedVisible = rows.filter((ch) => chaptersState.selected.has(ch.url)).length;
  checkAll.checked = rows.length > 0 && selectedVisible === rows.length;
  checkAll.indeterminate = selectedVisible > 0 && selectedVisible < rows.length;

  rows.forEach((ch) => {
    const index = chaptersState.chapters.indexOf(ch) + 1;
    const row = el("tr", {
      class: ch.hidden ? "chapter-hidden" : "",
      "data-url": ch.url,
    });
    const checkCell = el("td", { class: "check-col" });
    const check = el("input", { type: "checkbox", "aria-label": "Select " + (ch.name || "chapter") });
    check.checked = chaptersState.selected.has(ch.url);
    check.addEventListener("change", () => {
      if (check.checked) chaptersState.selected.add(ch.url);
      else chaptersState.selected.delete(ch.url);
      updateSelection();
    });
    checkCell.appendChild(check);
    row.appendChild(checkCell);
    row.appendChild(el("td", { class: "num muted", text: String(index) }));

    const titleCell = el("td", { class: "col-title" });
    const link = el("button", {
      type: "button",
      class: "chapter-link",
      text: ch.name || "(untitled chapter)",
      title: "Open chapter",
    });
    link.addEventListener("click", () => openReader(ch));
    titleCell.appendChild(link);
    row.appendChild(titleCell);

    row.appendChild(el("td", { class: "nowrap muted", text: ch.date || "—" }));
    const stateInfo = chapterState(ch);
    row.appendChild(el("td", {}, [
      el("span", { class: "state-pill " + stateInfo.className, text: stateInfo.label }),
    ]));
    const tagCell = el("td", { class: "tag-cell" });
    const tagChip = el("button", {
      type: "button",
      class: "chip tag-chip" + (ch.tag ? "" : " empty"),
      text: ch.tag || "No tag",
      title: ch.tag ? "Edit tag" : "Set a tag",
    });
    tagChip.addEventListener("click", (event) => {
      event.stopPropagation();
      tagChapter(ch);
    });
    tagCell.appendChild(tagChip);
    row.appendChild(tagCell);
    row.appendChild(chapterActionsCell(ch));

    row.addEventListener("dblclick", (event) => {
      if (event.target.closest("button, input, a")) return;
      openReader(ch);
    });
    body.appendChild(row);
  });

  updateSelection();
}

function updateSelection() {
  const count = chaptersState.selected.size;
  qs("#selection-count").textContent = count + (count === 1 ? " selected" : " selected");
  qs("#rename-selected").disabled = count !== 1;
  qs("#move-up").disabled = count !== 1;
  qs("#move-down").disabled = count !== 1;

  const selected = chaptersState.chapters.filter((ch) => chaptersState.selected.has(ch.url));
  const tagInput = qs("#tag-input");
  if (selected.length && selected.every((ch) => ch.tag === selected[0].tag)) {
    tagInput.placeholder = selected[0].tag || "Chapter tag";
  } else {
    tagInput.placeholder = "Chapter tag";
  }

  const rows = visibleChapters();
  const checkAll = qs("#check-all");
  const selectedVisible = rows.filter((ch) => chaptersState.selected.has(ch.url)).length;
  checkAll.checked = rows.length > 0 && selectedVisible === rows.length;
  checkAll.indeterminate = selectedVisible > 0 && selectedVisible < rows.length;
}

function selectedUrls() {
  return chaptersState.chapters
    .filter((ch) => chaptersState.selected.has(ch.url))
    .map((ch) => ch.url);
}

function chipButton(label, className, onClick, title, disabled) {
  const classes = "chip" + (className ? " " + className : "");
  const node = el("button", { type: "button", class: classes, text: label });
  if (title) node.title = title;
  node.disabled = !!disabled;
  node.addEventListener("click", (event) => {
    event.stopPropagation();
    if (!node.disabled) onClick();
  });
  return node;
}

function chapterActionsCell(ch) {
  const cell = el("td", { class: "actions-cell" });
  const actions = el("div", { class: "chapter-actions" });
  const index = chaptersState.chapters.indexOf(ch);
  actions.appendChild(chipButton("Edit name", "chip-name", () => renameChapter(ch), "Edit the chapter name"));
  actions.appendChild(chipButton("Edit text", "chip-text", () => editChapter(ch), "Open in the editor"));
  const refetchChip = chipButton("Refetch", "chip-refetch", () => refetchChapter(ch, refetchChip), "Fetch the chapter again and compare it with the current version");
  actions.appendChild(refetchChip);
  actions.appendChild(chipButton(
    ch.hidden ? "Show" : "Hide",
    "chip-toggle",
    () => toggleHiddenChapter(ch),
    ch.hidden ? "Show this chapter" : "Hide this chapter",
  ));
  actions.appendChild(chipButton("↑", "chip-move", () => moveChapter(ch, -1), "Move up", index <= 0));
  actions.appendChild(chipButton("↓", "chip-move", () => moveChapter(ch, 1), "Move down", index >= chaptersState.chapters.length - 1));
  actions.appendChild(el("a", {
    class: "chip chip-link",
    href: ch.url,
    target: "_blank",
    rel: "noopener",
    title: "Open on Royal Road",
    text: "Royal Road",
  }));
  cell.appendChild(actions);
  return cell;
}

async function renameChapter(chapter) {
  const name = await promptDialog("Rename chapter", "Chapter name", chapter.name || "");
  if (name === null || !name.trim()) return;
  try {
    await sendJSON("/api/books/" + encodeURIComponent(chaptersState.bookId) + "/chapters/rename", "POST", {
      url: chapter.url,
      name: name.trim(),
    });
    toast("success", "Chapter renamed", name.trim());
    await loadBook(chaptersState.bookId);
  } catch (err) {
    showError(err);
  }
}

function editChapter(chapter) {
  window.location.href = "/editor?book=" + encodeURIComponent(chaptersState.bookId) +
    "&file=" + encodeURIComponent(chapter.filename || "");
}

async function refetchChapter(chapter, button) {
  if (!chaptersState.bookId) return;
  if (button) {
    button.disabled = true;
    button.textContent = "Fetching…";
  }
  try {
    const data = await sendJSON(
      "/api/books/" + encodeURIComponent(chaptersState.bookId) + "/chapters/refetch",
      "POST",
      { url: chapter.url },
    );
    openRefetchCompare(chapter, data);
  } catch (err) {
    showError(err);
  } finally {
    if (button) {
      button.disabled = false;
      button.textContent = "Refetch";
    }
  }
}

function openRefetchCompare(chapter, data) {
  const wrap = el("div", { class: "refetch-wrap" });
  if (!data.changed) {
    wrap.appendChild(el("p", { class: "muted refetch-same", text: "No differences detected between the current and fetched content." }));
  }
  const grid = el("div", { class: "refetch-compare" });
  grid.appendChild(refetchPane("Current version", data.old_html));
  grid.appendChild(refetchPane("New fetch", data.new_html));
  wrap.appendChild(grid);

  openModal({
    title: "Refetch: " + (chapter.name || "chapter"),
    wide: true,
    body: wrap,
    actions: [
      { label: "Keep current" },
      {
        label: "Accept new fetch",
        class: "primary",
        onClick: async () => {
          await sendJSON(
            "/api/books/" + encodeURIComponent(chaptersState.bookId) + "/chapters/refetch/accept",
            "POST",
            { token: data.token },
          );
          toast("success", "Chapter replaced", chapter.name || "");
          await loadBook(chaptersState.bookId);
        },
      },
    ],
  });
}

function refetchPane(label, html) {
  const pane = el("section", { class: "refetch-pane" });
  pane.appendChild(el("div", { class: "refetch-pane-head", text: label }));
  const body = el("div", { class: "chapter-content refetch-pane-body" });
  body.innerHTML = html || '<p class="muted">(empty)</p>';
  pane.appendChild(body);
  return pane;
}

async function toggleHiddenChapter(chapter) {
  if (!chaptersState.bookId) return;
  try {
    await sendJSON("/api/books/" + encodeURIComponent(chaptersState.bookId) + "/chapters/hide", "POST", {
      urls: [chapter.url],
      hidden: !chapter.hidden,
    });
    toast("success", chapter.hidden ? "Chapter shown" : "Chapter hidden", chapter.name || "");
    await loadBook(chaptersState.bookId);
  } catch (err) {
    showError(err);
  }
}

async function tagChapter(chapter) {
  if (!chaptersState.bookId) return;
  const tag = await promptDialog("Chapter tag", "Tag (leave empty to clear)", chapter.tag || "");
  if (tag === null) return;
  const value = tag.trim();
  try {
    await sendJSON("/api/books/" + encodeURIComponent(chaptersState.bookId) + "/chapters/tag", "POST", {
      urls: [chapter.url],
      tag: value,
    });
    toast("success", value ? "Tag applied" : "Tag cleared", chapter.name || "");
    await loadBook(chaptersState.bookId);
  } catch (err) {
    showError(err);
  }
}

async function moveChapter(chapter, direction) {
  await moveChapterByUrl(chapter.url, direction);
}

async function refreshList() {
  if (!chaptersState.bookId) return;
  const button = qs("#refresh-list");
  setBusy(button, true, "Checking…");
  try {
    await sendJSON("/api/books/" + encodeURIComponent(chaptersState.bookId) + "/chapters/list", "POST", {});
    toast("success", "Chapter list refreshed", chaptersState.book ? chaptersState.book.title : "");
    await loadBook(chaptersState.bookId);
  } catch (err) {
    if (err.status === 410 && err.data && err.data.notification) {
      showEvent(err.data, "warning", "Book deleted", "Royal Road returned 404. The book is marked Deleted.");
      await loadBook(chaptersState.bookId);
    } else if (/410/.test(String(err.message))) {
      toast("warning", "Book deleted", "Royal Road returned 404. The book is marked Deleted.");
    } else {
      showError(err);
    }
  } finally {
    setBusy(button, false);
  }
}

async function fetchChapters(onlySelected) {
  if (!chaptersState.bookId || chaptersState.starting || chaptersState.jobId) return;
  let urls = onlySelected ? selectedUrls() : [];
  if (!onlySelected) {
    const pool = chaptersState.selected.size
      ? chaptersState.chapters.filter((ch) => chaptersState.selected.has(ch.url))
      : chaptersState.chapters;
    urls = pool.filter((ch) => !ch.hidden && (!ch.fetched || !ch.has_html)).map((ch) => ch.url);
  }
  if (!urls.length) {
    toast("info", "Nothing to fetch", onlySelected ? "Select at least one chapter." : "Every chapter already has content.");
    return;
  }
  chaptersState.starting = true;
  try {
    const data = await sendJSON(
      "/api/books/" + encodeURIComponent(chaptersState.bookId) + "/chapters/fetch",
      "POST",
      { urls: urls },
    );
    toast("info", "Chapter fetch started", urls.length + " chapter(s) queued.");
    startJob(data.job);
  } catch (err) {
    showError(err);
  } finally {
    chaptersState.starting = false;
  }
}

async function setHidden(hidden) {
  if (!chaptersState.bookId) return;
  const urls = selectedUrls();
  if (!urls.length) {
    toast("info", "Nothing selected", "Select chapters first.");
    return;
  }
  try {
    await sendJSON("/api/books/" + encodeURIComponent(chaptersState.bookId) + "/chapters/hide", "POST", {
      urls: urls,
      hidden: hidden,
    });
    toast("success", hidden ? "Chapters hidden" : "Chapters visible", urls.length + " chapter(s) updated.");
    await loadBook(chaptersState.bookId);
  } catch (err) {
    showError(err);
  }
}

async function renameSelected() {
  const urls = selectedUrls();
  if (urls.length !== 1) return;
  const chapter = chaptersState.chapters.find((ch) => ch.url === urls[0]);
  if (chapter) await renameChapter(chapter);
}

async function applyTag() {
  if (!chaptersState.bookId) return;
  const urls = selectedUrls();
  if (!urls.length) {
    toast("info", "Nothing selected", "Select chapters first.");
    return;
  }
  const tag = qs("#tag-input").value.trim();
  try {
    await sendJSON("/api/books/" + encodeURIComponent(chaptersState.bookId) + "/chapters/tag", "POST", {
      urls: urls,
      tag: tag,
    });
    toast("success", tag ? "Tag applied" : "Tag cleared", urls.length + " chapter(s) updated.");
    qs("#tag-input").value = "";
    await loadBook(chaptersState.bookId);
  } catch (err) {
    showError(err);
  }
}

async function deleteSelected() {
  if (!chaptersState.bookId) return;
  const urls = selectedUrls();
  if (!urls.length) {
    toast("info", "Nothing selected", "Select chapters first.");
    return;
  }
  const ok = await confirmDialog(
    "Delete chapters",
    "Delete " + urls.length + " chapter(s) from the list and remove their HTML files? The EPUB is rebuilt afterwards.",
    { confirmLabel: "Delete", danger: true },
  );
  if (!ok) return;
  try {
    const data = await requestJSON("/api/books/" + encodeURIComponent(chaptersState.bookId) + "/chapters", {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ urls: urls }),
    });
    showEvent(data, "success", "Chapters deleted", urls.length + " removed.");
    await loadBook(chaptersState.bookId);
  } catch (err) {
    showError(err);
  }
}

async function moveSelected(direction) {
  const urls = selectedUrls();
  if (urls.length !== 1) return;
  await moveChapterByUrl(urls[0], direction);
}

async function moveChapterByUrl(url, direction) {
  const list = chaptersState.chapters.slice();
  const index = list.findIndex((ch) => ch.url === url);
  const target = index + direction;
  if (index < 0 || target < 0 || target >= list.length) return;
  const [item] = list.splice(index, 1);
  list.splice(target, 0, item);
  try {
    await sendJSON("/api/books/" + encodeURIComponent(chaptersState.bookId) + "/chapters/reorder", "POST", {
      urls: list.map((ch) => ch.url),
    });
    chaptersState.chapters = list;
    toast("success", "Order saved", item.name || "");
    await loadBook(chaptersState.bookId);
  } catch (err) {
    showError(err);
  }
}

function startJob(job) {
  if (!job) return;
  chaptersState.jobId = job.id;
  if (chaptersState.stopJob) chaptersState.stopJob();
  qs("#job-panel").hidden = false;
  chaptersState.stopJob = pollJob(job.id, {
    onUpdate: renderJob,
    onDone: finishJob,
    onError: (err) => {
      qs("#job-panel").hidden = true;
      showError(err);
    },
  });
}

function renderJob(job) {
  if (!job) return;
  const percent = jobPercent(job);
  qs("#job-panel").hidden = false;
  qs("#job-fill").style.width = percent + "%";
  qs("#job-percent").textContent = percent + "%";
  qs("#job-label").textContent = "Fetching chapter content";
  qs("#job-detail").textContent = jobSummary(job) + (job.eta_seconds ? " · " + fmtEta(job.eta_seconds) : "");
  qs("#job-cancel").hidden = job.status !== "running";
}

function finishJob(job) {
  qs("#job-cancel").hidden = true;
  chaptersState.stopJob = null;
  chaptersState.jobId = null;
  // Finished jobs are reported once by the server notification store.
  if (!job) return;
  const panel = qs("#job-panel");
  window.setTimeout(() => { panel.hidden = true; }, 3500);
  if (chaptersState.bookId) loadBook(chaptersState.bookId);
}

async function cancelJob() {
  if (!chaptersState.jobId) return;
  try {
    await sendJSON("/api/jobs/" + encodeURIComponent(chaptersState.jobId) + "/cancel", "POST", {});
  } catch (err) {
    showError(err);
  }
}

async function rebuildEpub(book) {
  toast("info", "Rebuilding EPUB", book.title || book.url);
  try {
    const data = await sendJSON("/api/books/" + encodeURIComponent(book.id) + "/epub", "POST", {});
    toast("success", "EPUB rebuilt", data.name);
  } catch (err) {
    showError(err);
  }
}

function openReader(chapter) {
  const tabs = el("div", { class: "reader-tabs" });
  const contentTab = el("button", { type: "button", class: "reader-tab active", text: "Reader" });
  const previewTab = el("button", { type: "button", class: "reader-tab", text: "Formatting" });
  const pane = el("div", { class: "reader-pane" });
  tabs.appendChild(contentTab);
  if (chaptersState.showPreview) tabs.appendChild(previewTab);

  const body = el("div", { class: "reader" });
  const top = el("div", { class: "reader-top" });
  top.appendChild(tabs);
  const source = el("a", {
    class: "reader-source",
    href: chapter.url,
    target: "_blank",
    rel: "noopener",
    text: "Royal Road",
  });
  top.appendChild(source);
  body.appendChild(top);
  body.appendChild(pane);

  let loadedPreview = false;
  const loadContent = async () => {
    contentTab.classList.add("active");
    previewTab.classList.remove("active");
    pane.innerHTML = "";
    pane.appendChild(el("p", { class: "muted", text: "Loading chapter…" }));
    try {
      const data = await getJSON(
        "/api/books/" + encodeURIComponent(chaptersState.bookId) + "/chapters/content?url=" + encodeURIComponent(chapter.url),
      );
      pane.innerHTML = "";
      const content = el("div", { class: "chapter-content" });
      content.innerHTML = data.html || "";
      pane.appendChild(content);
    } catch (err) {
      pane.innerHTML = "";
      pane.appendChild(el("p", { class: "error", text: err.message }));
    }
  };

  const loadPreview = async () => {
    previewTab.classList.add("active");
    contentTab.classList.remove("active");
    pane.innerHTML = "";
    pane.appendChild(el("p", { class: "muted", text: "Building preview…" }));
    try {
      const data = await getJSON(
        "/api/books/" + encodeURIComponent(chaptersState.bookId) + "/chapters/preview?url=" + encodeURIComponent(chapter.url),
      );
      pane.innerHTML = "";
      const pre = el("div", { class: "chapter-preview" });
      (data.segments || []).forEach((segment) => {
        const span = el("span", { class: "preview-segment", text: segment.text });
        (segment.tags || []).forEach((tag) => span.classList.add(tag));
        pre.appendChild(span);
      });
      pane.appendChild(pre);
    } catch (err) {
      pane.innerHTML = "";
      pane.appendChild(el("p", { class: "error", text: err.message }));
    }
  };

  contentTab.addEventListener("click", loadContent);
  if (chaptersState.showPreview) {
    previewTab.addEventListener("click", () => {
      if (!loadedPreview) loadedPreview = true;
      loadPreview();
    });
  }

  const handle = openModal({
    title: chapter.name || "Chapter",
    wide: true,
    body: body,
    actions: [
      {
        label: "Edit file",
        class: "primary",
        onClick: () => {
          window.location.href = "/editor?book=" + encodeURIComponent(chaptersState.bookId) +
            "&file=" + encodeURIComponent(chapter.filename || "");
          return false;
        },
      },
      { label: "Close" },
    ],
  });
  if (handle) loadContent();
}

document.addEventListener("DOMContentLoaded", initChapters);
