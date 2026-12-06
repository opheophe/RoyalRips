"use strict";

const EDITOR_VIEW_KEY = "royalrips.editor.view";

const editorState = {
  bookId: "",
  books: [],
  chapters: [],
  orphans: [],
  filename: "",
  original: "",
  dirty: false,
  view: "split",
  previewTimer: null,
  previewToken: 0,
};

const VIEW_MODES = ["split", "source", "preview"];

const FORMAT_TAGS = {
  strong: ["<strong>", "</strong>", "bold text"],
  em: ["<em>", "</em>", "italic text"],
  h2: ["<h2>", "</h2>", "Heading"],
  h3: ["<h3>", "</h3>", "Heading"],
  p: ["<p>", "</p>", "Paragraph text"],
  blockquote: ["<blockquote>", "</blockquote>", "Quote"],
};

function initEditor() {
  qs("#editor-book").addEventListener("change", async (event) => {
    if (!(await confirmDiscard())) {
      event.target.value = editorState.bookId;
      return;
    }
    loadFiles(event.target.value, true);
  });
  qs("#editor-save").addEventListener("click", saveFile);
  qs("#editor-rebuild").addEventListener("click", rebuildEpub);

  VIEW_MODES.forEach((mode) => {
    const button = qs("#editor-view-" + mode);
    if (button) button.addEventListener("click", () => setView(mode));
  });
  qsa("#editor-format button").forEach((button) => {
    button.addEventListener("click", () => applyFormat(button.dataset.format));
  });

  try {
    const saved = localStorage.getItem(EDITOR_VIEW_KEY);
    if (saved && VIEW_MODES.includes(saved)) editorState.view = saved;
  } catch (_) {}
  applyView(editorState.view);

  const text = qs("#editor-text");
  text.addEventListener("input", onEditorChanged);
  text.addEventListener("keyup", updateStatus);
  text.addEventListener("click", updateStatus);
  text.addEventListener("scroll", updateStatus);
  text.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
      event.preventDefault();
      saveFile();
      return;
    }
    if (event.key === "Tab") {
      event.preventDefault();
      const start = text.selectionStart;
      const end = text.selectionEnd;
      text.value = text.value.slice(0, start) + "  " + text.value.slice(end);
      text.selectionStart = text.selectionEnd = start + 2;
      onEditorChanged();
    }
  });

  window.addEventListener("beforeunload", (event) => {
    if (!editorState.dirty) return;
    event.preventDefault();
    event.returnValue = "";
  });

  loadBooks();
}

async function loadBooks() {
  try {
    const data = await getJSON("/api/editor/books");
    editorState.books = data.books || [];
    const select = qs("#editor-book");
    select.innerHTML = "";
    if (!editorState.books.length) {
      select.appendChild(el("option", { value: "", text: "No books in the library" }));
      select.disabled = true;
      return;
    }
    select.appendChild(el("option", { value: "", text: "Choose a book…" }));
    editorState.books.forEach((book) => {
      select.appendChild(el("option", {
        value: book.id,
        text: (book.author ? book.author + " — " : "") + (book.title || book.url),
      }));
    });

    const params = new URLSearchParams(window.location.search);
    let wanted = params.get("book") || "";
    if (!wanted) {
      try { wanted = localStorage.getItem("royalrips.lastBook") || ""; } catch (_) {}
    }
    if (!wanted || !editorState.books.some((book) => book.id === wanted)) {
      wanted = editorState.books[0].id;
    }
    select.value = wanted;
    await loadFiles(wanted, true, params.get("file") || "");
  } catch (err) {
    showError(err);
  }
}

async function loadFiles(bookId, autoSelect, preferredFile) {
  editorState.bookId = bookId;
  try { localStorage.setItem("royalrips.lastBook", bookId); } catch (_) {}
  const chaptersLink = qs("#editor-chapters-link");
  chaptersLink.href = bookId ? "/chapters?book=" + encodeURIComponent(bookId) : "/chapters";

  try {
    const data = await getJSON("/api/editor/files?book=" + encodeURIComponent(bookId));
    editorState.chapters = data.chapters || [];
    editorState.orphans = data.orphans || [];
    renderFileList();

    if (!autoSelect) {
      if (editorState.filename && !fileExists(editorState.filename)) clearEditor();
      return;
    }
    let wanted = preferredFile || "";
    if (!wanted || !fileExists(wanted)) {
      const first = editorState.chapters.find((chapter) => chapter.has_html);
      wanted = first ? first.filename : (editorState.orphans[0] || "");
    }
    if (wanted) await loadFile(wanted, true);
    else clearEditor();
  } catch (err) {
    showError(err);
  }
}

function fileExists(name) {
  return editorState.chapters.some((chapter) => chapter.has_html && chapter.filename === name) ||
    editorState.orphans.includes(name);
}

function renderFileList() {
  const list = qs("#editor-file-list");
  list.innerHTML = "";
  const files = [];
  editorState.chapters.forEach((chapter) => {
    if (chapter.has_html) files.push({ filename: chapter.filename, name: chapter.name, hidden: chapter.hidden });
  });
  editorState.orphans.forEach((name) => files.push({ filename: name, name: name, orphan: true }));
  qs("#editor-file-count").textContent = files.length ? files.length + " file(s)" : "";

  if (!files.length) {
    list.appendChild(el("p", { class: "muted empty-note", text: "No chapter files yet." }));
  }
  files.forEach((file) => {
    const button = el("button", {
      type: "button",
      class: "file-item" + (file.filename === editorState.filename ? " active" : ""),
    });
    button.appendChild(el("span", { class: "file-name", text: file.name || file.filename }));
    button.appendChild(el("span", { class: "file-sub", text: file.filename }));
    if (file.hidden) button.appendChild(el("span", { class: "file-flag", text: "hidden" }));
    if (file.orphan) button.appendChild(el("span", { class: "file-flag", text: "orphan" }));
    button.addEventListener("click", () => chooseFile(file.filename));
    list.appendChild(button);
  });

  const missing = editorState.chapters.filter((chapter) => !chapter.has_html);
  const missingWrap = qs("#editor-missing-wrap");
  const missingList = qs("#editor-missing-list");
  missingList.innerHTML = "";
  missingWrap.hidden = !missing.length;
  missing.forEach((chapter) => {
    const row = el("div", { class: "missing-item" });
    row.appendChild(el("span", { class: "file-name", text: chapter.name }));
    const fetch = el("button", { type: "button", class: "mini btn-run", text: "Fetch" });
    fetch.addEventListener("click", () => fetchMissing(chapter, fetch));
    row.appendChild(fetch);
    missingList.appendChild(row);
  });
}

async function chooseFile(filename) {
  if (filename === editorState.filename) return;
  if (!(await confirmDiscard())) return;
  await loadFile(filename, false);
}

async function confirmDiscard() {
  if (!editorState.dirty) return true;
  return confirmDialog(
    "Discard changes",
    "The current chapter has unsaved changes. Discard them?",
    { confirmLabel: "Discard", danger: true },
  );
}

async function loadFile(filename, quiet) {
  try {
    const data = await getJSON(
      "/api/editor/file?book=" + encodeURIComponent(editorState.bookId) +
      "&filename=" + encodeURIComponent(filename),
    );
    const text = qs("#editor-text");
    text.value = data.content || "";
    text.disabled = false;
    qs("#editor-save").disabled = false;
    qs("#editor-empty").hidden = true;
    qs("#editor-panes").hidden = false;
    editorState.filename = filename;
    editorState.original = text.value;
    try { localStorage.setItem("royalrips.lastFile", filename); } catch (_) {}
    setDirty(false);
    qs("#editor-file-name").textContent = filename;
    renderFileList();
    updateStatus();
    if (editorState.view !== "source") renderPreview();
    if (!quiet) text.focus();
  } catch (err) {
    showError(err);
  }
}

function clearEditor() {
  const text = qs("#editor-text");
  text.value = "";
  text.disabled = true;
  qs("#editor-panes").hidden = true;
  qs("#editor-save").disabled = true;
  qs("#editor-empty").hidden = false;
  qs("#editor-file-name").textContent = "No file selected";
  const render = qs("#editor-render");
  if (render) render.innerHTML = '<p class="muted">The rendered chapter appears here.</p>';
  editorState.filename = "";
  editorState.original = "";
  setDirty(false);
  updateStatus();
}

function setDirty(dirty) {
  editorState.dirty = !!dirty;
  qs("#editor-dirty").hidden = !editorState.dirty;
}

function onEditorChanged() {
  setDirty(qs("#editor-text").value !== editorState.original);
  updateStatus();
  schedulePreview();
}

function updateStatus() {
  const text = qs("#editor-text");
  const value = text.value || "";
  const lines = value.split("\n");
  let line = 1;
  let column = 1;
  const upto = value.slice(0, text.selectionStart || 0);
  line = upto.split("\n").length;
  column = upto.length - upto.lastIndexOf("\n");
  qs("#editor-cursor").textContent = "Ln " + line + ", Col " + column;
  qs("#editor-chars").textContent = value.length + " characters · " + lines.length + " lines";
}

function applyView(mode) {
  const next = VIEW_MODES.includes(mode) ? mode : "split";
  editorState.view = next;
  const panes = qs("#editor-panes");
  if (panes) {
    VIEW_MODES.forEach((item) => panes.classList.remove("view-" + item));
    panes.classList.add("view-" + next);
  }
  VIEW_MODES.forEach((item) => {
    const button = qs("#editor-view-" + item);
    if (button) button.classList.toggle("active", item === next);
  });
  try { localStorage.setItem(EDITOR_VIEW_KEY, next); } catch (_) {}
  schedulePreview();
}

function setView(mode) {
  applyView(mode);
}

function schedulePreview() {
  if (editorState.view === "source") return;
  if (!editorState.filename || !editorState.bookId) return;
  if (editorState.previewTimer) window.clearTimeout(editorState.previewTimer);
  editorState.previewTimer = window.setTimeout(renderPreview, 350);
}

async function renderPreview() {
  if (!editorState.filename || !editorState.bookId) return;
  const html = qs("#editor-text").value;
  const token = ++editorState.previewToken;
  try {
    const data = await sendJSON("/api/editor/preview", "POST", {
      book: editorState.bookId,
      html: html,
    });
    if (token !== editorState.previewToken) return;
    const target = qs("#editor-render");
    target.innerHTML = data.html || "";
    if (!target.textContent.trim() && !target.querySelector("img")) {
      target.innerHTML = '<p class="muted">Nothing to preview yet.</p>';
    }
  } catch (err) {
    if (token !== editorState.previewToken) return;
    qs("#editor-render").innerHTML = '<p class="error">' + escapeHtml(err.message) + "</p>";
  }
}

function insertAround(before, after, placeholder) {
  const text = qs("#editor-text");
  if (text.disabled) return;
  const start = text.selectionStart || 0;
  const end = text.selectionEnd || start;
  const hasSelection = end > start;
  const inner = hasSelection ? text.value.slice(start, end) : (placeholder || "");
  text.value = text.value.slice(0, start) + before + inner + after + text.value.slice(end);
  if (hasSelection) {
    text.selectionStart = start + before.length;
    text.selectionEnd = start + before.length + inner.length;
  } else {
    text.selectionStart = text.selectionEnd = start + before.length;
  }
  text.focus();
  onEditorChanged();
}

async function applyFormat(kind) {
  if (kind === "link") {
    const url = await promptDialog("Insert link", "Address", "https://");
    if (url === null || !url.trim()) return;
    insertAround('<a href="' + escapeHtml(url.trim()) + '">', "</a>", "link text");
    return;
  }
  const tags = FORMAT_TAGS[kind];
  if (!tags) return;
  insertAround(tags[0], tags[1], tags[2]);
}

async function saveFile() {
  if (!editorState.filename || !editorState.bookId) return;
  const button = qs("#editor-save");
  const html = qs("#editor-text").value;
  setBusy(button, true, "Saving…");
  try {
    await requestJSON("/api/editor/file", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        book: editorState.bookId,
        filename: editorState.filename,
        html: html,
      }),
    });
    editorState.original = html;
    setDirty(false);
    toast("success", "Chapter saved", editorState.filename + " saved and the EPUB rebuilt.");
    await loadFiles(editorState.bookId, false);
  } catch (err) {
    showError(err);
  } finally {
    setBusy(button, false);
  }
}

async function fetchMissing(chapter, button) {
  setBusy(button, true, "Fetching…");
  try {
    await sendJSON("/api/editor/fetch", "POST", {
      book: editorState.bookId,
      url: chapter.url,
    });
    toast("success", "Chapter fetched", chapter.name);
    await loadFiles(editorState.bookId, false);
    await loadFile(chapter.filename, true);
  } catch (err) {
    showError(err);
  } finally {
    setBusy(button, false);
  }
}

async function rebuildEpub() {
  if (!editorState.bookId) return;
  toast("info", "Rebuilding EPUB", "");
  try {
    const data = await sendJSON("/api/books/" + encodeURIComponent(editorState.bookId) + "/epub", "POST", {});
    toast("success", "EPUB rebuilt", data.name);
  } catch (err) {
    showError(err);
  }
}

document.addEventListener("DOMContentLoaded", initEditor);
