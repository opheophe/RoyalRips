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
  activePane: "source",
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
    // Keep the text selection in whichever pane is being edited when a
    // toolbar button is pressed.
    button.addEventListener("mousedown", (event) => event.preventDefault());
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
  text.addEventListener("focus", () => { editorState.activePane = "source"; });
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

  const render = qs("#editor-render");
  render.setAttribute("contenteditable", "false");
  render.addEventListener("focusin", () => {
    editorState.activePane = "rich";
    prepareRichEditing();
  });
  render.addEventListener("input", onPreviewChanged);
  render.addEventListener("keyup", updateStatus);
  render.addEventListener("click", updateStatus);
  render.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
      event.preventDefault();
      saveFile();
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
    setRichEditing(true);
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
  setRichEditing(false);
  const render = qs("#editor-render");
  if (render) render.innerHTML = '<p class="muted">Choose a chapter file to edit the rendered text here.</p>';
  editorState.filename = "";
  editorState.original = "";
  editorState.activePane = "source";
  setDirty(false);
  updateStatus();
}

function setDirty(dirty) {
  editorState.dirty = !!dirty;
  qs("#editor-dirty").hidden = !editorState.dirty;
}

function setRichEditing(enabled) {
  const render = qs("#editor-render");
  if (!render) return;
  render.setAttribute("contenteditable", enabled ? "true" : "false");
  render.setAttribute("spellcheck", enabled ? "true" : "false");
  render.classList.toggle("is-editable", !!enabled);
}

function prepareRichEditing() {
  try {
    document.execCommand("styleWithCSS", false, false);
    document.execCommand("defaultParagraphSeparator", false, "p");
  } catch (_) {
    /* older browsers fall back to their own defaults */
  }
}

function onEditorChanged() {
  setDirty(qs("#editor-text").value !== editorState.original);
  updateStatus();
  schedulePreview();
}

function onPreviewChanged() {
  if (!editorState.filename) return;
  if (editorState.previewTimer) {
    window.clearTimeout(editorState.previewTimer);
    editorState.previewTimer = null;
  }
  const html = htmlFromPreview();
  qs("#editor-text").value = html;
  setDirty(html !== editorState.original);
  updateStatus();
}

function updateStatus() {
  const text = qs("#editor-text");
  const value = text.value || "";
  const lines = value.split("\n");
  if (editorState.activePane === "rich") {
    const rendered = qs("#editor-render");
    const renderedText = rendered ? (rendered.innerText || "") : "";
    qs("#editor-cursor").textContent = "Rendered view";
    qs("#editor-chars").textContent = renderedText.length + " characters · " + lines.length + " HTML lines";
    return;
  }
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
  if (next === "source") editorState.activePane = "source";
  if (next === "preview") editorState.activePane = "rich";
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
  if (next !== "source" && editorState.filename) renderPreview();
}

function setView(mode) {
  applyView(mode);
}

function schedulePreview() {
  if (editorState.view === "source") return;
  if (editorState.activePane === "rich") return;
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

function canEditRich() {
  const render = qs("#editor-render");
  return editorState.activePane === "rich" &&
    render &&
    render.getAttribute("contenteditable") === "true";
}

function saveRichSelection() {
  const render = qs("#editor-render");
  const selection = window.getSelection();
  if (!render || !selection || !selection.rangeCount) return null;
  const range = selection.getRangeAt(0);
  if (!render.contains(range.commonAncestorContainer)) return null;
  return range.cloneRange();
}

function restoreRichSelection(range) {
  const render = qs("#editor-render");
  if (!render) return;
  render.focus({ preventScroll: true });
  if (!range) return;
  const selection = window.getSelection();
  selection.removeAllRanges();
  selection.addRange(range);
}

function applyRichFormat(kind) {
  const render = qs("#editor-render");
  if (!render || render.getAttribute("contenteditable") !== "true") return;
  render.focus({ preventScroll: true });
  try {
    document.execCommand("styleWithCSS", false, false);
    if (kind === "strong") document.execCommand("bold", false, null);
    else if (kind === "em") document.execCommand("italic", false, null);
    else if (kind === "h2") document.execCommand("formatBlock", false, "H2");
    else if (kind === "h3") document.execCommand("formatBlock", false, "H3");
    else if (kind === "p") document.execCommand("formatBlock", false, "P");
    else if (kind === "blockquote") document.execCommand("formatBlock", false, "BLOCKQUOTE");
  } catch (_) {
    return;
  }
  onPreviewChanged();
}

function insertRichLink(url) {
  const render = qs("#editor-render");
  if (!render) return;
  render.focus({ preventScroll: true });
  const selection = window.getSelection();
  if (selection && selection.rangeCount && !selection.isCollapsed) {
    document.execCommand("createLink", false, url);
  } else {
    document.execCommand(
      "insertHTML",
      false,
      '<a href="' + escapeHtml(url) + '">' + escapeHtml(url) + "</a>",
    );
  }
  onPreviewChanged();
}

async function applyFormat(kind) {
  if (kind === "link") {
    const rich = canEditRich();
    const savedRange = rich ? saveRichSelection() : null;
    const url = await promptDialog("Insert link", "Address", "https://");
    if (url === null || !url.trim()) return;
    if (rich) {
      restoreRichSelection(savedRange);
      insertRichLink(url.trim());
    } else {
      insertAround('<a href="' + escapeHtml(url.trim()) + '">', "</a>", "link text");
    }
    return;
  }
  if (canEditRich()) {
    applyRichFormat(kind);
    return;
  }
  const tags = FORMAT_TAGS[kind];
  if (!tags) return;
  insertAround(tags[0], tags[1], tags[2]);
}

// Turn the live rendered DOM back into a safe, portable HTML string. The
// preview shows absolute image URLs so the browser can load them; the stored
// file needs the relative "images/..." form.
function htmlFromPreview() {
  const render = qs("#editor-render");
  const clone = render.cloneNode(true);
  const prefix = "/api/books/" + encodeURIComponent(editorState.bookId) + "/images/";

  clone.querySelectorAll("img[src]").forEach((img) => {
    const src = img.getAttribute("src") || "";
    if (src.startsWith(prefix)) {
      img.setAttribute("src", "images/" + src.slice(prefix.length));
    }
  });

  // Browsers can emit styled spans for bold/italic. Convert them to plain tags
  // so the reader and EPUB keep the formatting.
  Array.from(clone.querySelectorAll("span[style]")).reverse().forEach((span) => {
    const style = (span.getAttribute("style") || "").toLowerCase();
    const tags = [];
    if (/font-weight\s*:\s*(bold|[6-9]00)/.test(style)) tags.push("b");
    if (/font-style\s*:\s*italic/.test(style)) tags.push("i");
    if (/text-decoration[^;]*underline/.test(style)) tags.push("u");
    if (!tags.length) {
      span.removeAttribute("style");
      return;
    }
    let html = span.innerHTML;
    tags.reverse().forEach((tag) => {
      html = "<" + tag + ">" + html + "</" + tag + ">";
    });
    span.outerHTML = html;
  });

  clone.querySelectorAll("*").forEach((node) => {
    Array.from(node.attributes).forEach((attr) => {
      const name = attr.name.toLowerCase();
      if (
        name === "style" ||
        name === "class" ||
        name === "contenteditable" ||
        name === "spellcheck" ||
        name.startsWith("data-") ||
        name.startsWith("on")
      ) {
        node.removeAttribute(attr.name);
      }
    });
  });

  return clone.innerHTML;
}

async function saveFile() {
  if (!editorState.filename || !editorState.bookId) return;
  const button = qs("#editor-save");
  const html = qs("#editor-text").value;
  setBusy(button, true, "Saving…");
  try {
    const data = await requestJSON("/api/editor/file", {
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
    showEvent(data, "success", "Chapter saved", editorState.filename + " saved and the EPUB rebuilt.");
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
