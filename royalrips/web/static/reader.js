"use strict";

const READER_POS_KEY = "royalrips.reader.position";
const READER_SIDEBAR_KEY = "royalrips.reader.sidebar";
const READER_SETTINGS_KEY = "royalrips.reader.settings";
const READER_SETTINGS_SIDEBAR_KEY = "royalrips.reader.settings.sidebar";

const READER_SETTINGS_DEFAULTS = { fontSize: 100, width: 780, fullWidth: false };

const readerState = {
  books: [],
  bookId: "",
  chapters: [],
  chapterUrl: "",
  chapterIndex: -1,
  saveTimer: null,
  restoring: false,
};

function initReader() {
  qs("#reader-book").addEventListener("change", (event) => selectBook(event.target.value));
  qs("#reader-collapse").addEventListener("click", () => setSidebar(false));
  qs("#reader-expand").addEventListener("click", () => setSidebar(true));
  qs("#reader-settings-collapse").addEventListener("click", () => setSettingsSidebar(false));
  qs("#reader-settings-expand").addEventListener("click", () => setSettingsSidebar(true));
  qs("#reader-next").addEventListener("click", () => goChapter(1));
  qs("#reader-scroll").addEventListener("scroll", scheduleSave);

  qs("#reader-font-size").addEventListener("input", updateSettings);
  qs("#reader-width").addEventListener("input", updateSettings);
  qs("#reader-full-width").addEventListener("change", updateSettings);
  loadSettings();

  try {
    const collapsed = localStorage.getItem(READER_SIDEBAR_KEY) === "0";
    if (collapsed) setSidebar(false);
    const settingsCollapsed = localStorage.getItem(READER_SETTINGS_SIDEBAR_KEY) === "0";
    if (settingsCollapsed) setSettingsSidebar(false);
  } catch (_) {}

  loadBooks();
}

async function loadBooks() {
  try {
    const data = await getJSON("/api/books?sort=author");
    readerState.books = data.books || [];
    const select = qs("#reader-book");
    select.innerHTML = "";
    if (!readerState.books.length) {
      select.appendChild(el("option", { value: "", text: "No books in the library" }));
      select.disabled = true;
      return;
    }
    select.appendChild(el("option", { value: "", text: "Choose a book…" }));
    readerState.books.forEach((book) => {
      select.appendChild(el("option", {
        value: book.id,
        text: (book.author ? book.author + " — " : "") + (book.title || book.url),
      }));
    });

    const params = new URLSearchParams(window.location.search);
    let wanted = params.get("book") || "";
    if (!wanted || !readerState.books.some((book) => book.id === wanted)) {
      wanted = readerState.books[0].id;
    }
    select.value = wanted;
    await selectBook(wanted);
  } catch (err) {
    showError(err);
  }
}

async function selectBook(bookId) {
  readerState.bookId = bookId;
  qs("#reader-chapters-link").href = bookId ? "/chapters?book=" + encodeURIComponent(bookId) : "/chapters";
  if (!bookId) return;
  try {
    const data = await getJSON("/api/books/" + encodeURIComponent(bookId) + "/chapters");
    const book = data.book || {};
    qs("#reader-book-title").textContent = book.title || "";
    qs("#reader-book-author").textContent = book.author || "";
    readerState.chapters = (book.chapters || []).filter((ch) => !ch.hidden && ch.has_html);
    renderChapterList();

    const saved = readPosition(bookId);
    let url = saved && saved.url;
    if (!url || !readerState.chapters.some((ch) => ch.url === url)) {
      url = readerState.chapters.length ? readerState.chapters[0].url : "";
    }
    if (url) {
      await openChapter(url, (saved && saved.scrollTop) || 0);
    } else {
      showEmpty();
    }
  } catch (err) {
    showError(err);
  }
}

function renderChapterList() {
  const list = qs("#reader-chapter-list");
  list.innerHTML = "";
  const chapters = readerState.chapters;
  qs("#reader-chapter-count").textContent = chapters.length ? chapters.length + " chapter(s)" : "";
  if (!chapters.length) {
    list.appendChild(el("p", { class: "muted empty-note", text: "No fetched chapters yet." }));
    return;
  }
  chapters.forEach((chapter) => {
    const item = el("button", {
      type: "button",
      class: "file-item" + (chapter.url === readerState.chapterUrl ? " active" : ""),
    });
    item.appendChild(el("span", { class: "file-name", text: chapter.name }));
    if (chapter.date) item.appendChild(el("span", { class: "file-sub", text: chapter.date }));
    item.addEventListener("click", () => openChapter(chapter.url, 0));
    list.appendChild(item);
  });
}

async function openChapter(url, scrollTop) {
  readerState.restoring = true;
  readerState.chapterUrl = url;
  readerState.chapterIndex = readerState.chapters.findIndex((ch) => ch.url === url);
  renderChapterList();

  const chapter = readerState.chapters[readerState.chapterIndex];
  const article = qs("#reader-article");
  qs("#reader-empty").hidden = true;
  article.hidden = false;
  qs("#reader-chapter-name").textContent = chapter ? chapter.name : "";
  qs("#reader-chapter-date").textContent = chapter && chapter.date ? chapter.date : "";
  const content = qs("#reader-content");
  content.innerHTML = '<p class="muted">Loading chapter…</p>';

  const hasNext = readerState.chapterIndex >= 0 && readerState.chapterIndex < readerState.chapters.length - 1;
  qs("#reader-next").disabled = !hasNext;

  try {
    const data = await getJSON(
      "/api/books/" + encodeURIComponent(readerState.bookId) +
      "/chapters/content?url=" + encodeURIComponent(url),
    );
    content.innerHTML = data.html || "";
  } catch (err) {
    content.innerHTML = '<p class="error">' + escapeHtml(err.message) + "</p>";
  }

  requestAnimationFrame(() => {
    qs("#reader-scroll").scrollTop = scrollTop || 0;
    readerState.restoring = false;
  });
}

function showEmpty() {
  readerState.chapterUrl = "";
  readerState.chapterIndex = -1;
  qs("#reader-empty").hidden = false;
  qs("#reader-article").hidden = true;
  qs("#reader-next").disabled = true;
  qs("#reader-chapter-name").textContent = "";
}

function goChapter(delta) {
  const index = readerState.chapterIndex + delta;
  if (index < 0 || index >= readerState.chapters.length) return;
  openChapter(readerState.chapters[index].url, 0);
}

function setSidebar(visible) {
  qs("#reader-layout").classList.toggle("sidebar-collapsed", !visible);
  qs("#reader-expand").hidden = visible;
  try { localStorage.setItem(READER_SIDEBAR_KEY, visible ? "1" : "0"); } catch (_) {}
}

function setSettingsSidebar(visible) {
  qs("#reader-layout").classList.toggle("settings-collapsed", !visible);
  qs("#reader-settings-expand").hidden = visible;
  try { localStorage.setItem(READER_SETTINGS_SIDEBAR_KEY, visible ? "1" : "0"); } catch (_) {}
}

function loadSettings() {
  let stored = {};
  try { stored = JSON.parse(localStorage.getItem(READER_SETTINGS_KEY) || "{}") || {}; } catch (_) {}
  const settings = Object.assign({}, READER_SETTINGS_DEFAULTS, stored);
  qs("#reader-font-size").value = settings.fontSize;
  qs("#reader-width").value = settings.width;
  qs("#reader-full-width").checked = !!settings.fullWidth;
  applySettings(settings);
}

function readSettings() {
  return {
    fontSize: Number(qs("#reader-font-size").value) || READER_SETTINGS_DEFAULTS.fontSize,
    width: Number(qs("#reader-width").value) || READER_SETTINGS_DEFAULTS.width,
    fullWidth: qs("#reader-full-width").checked,
  };
}

function updateSettings() {
  const settings = readSettings();
  applySettings(settings);
  try { localStorage.setItem(READER_SETTINGS_KEY, JSON.stringify(settings)); } catch (_) {}
}

function applySettings(settings) {
  const layout = qs("#reader-layout");
  layout.classList.toggle("reader-full-width", !!settings.fullWidth);
  layout.style.setProperty("--reader-font-size", (1.02 * settings.fontSize / 100).toFixed(3) + "rem");
  layout.style.setProperty("--reader-width", settings.width + "px");
  qs("#reader-font-size-value").textContent = settings.fontSize + "%";
  qs("#reader-width-value").textContent = settings.fullWidth ? "full" : settings.width + "px";
  qs("#reader-width").disabled = !!settings.fullWidth;
}

function readPosition(bookId) {
  try {
    const data = JSON.parse(localStorage.getItem(READER_POS_KEY) || "{}");
    const pos = data && data[bookId];
    return pos && typeof pos === "object" ? pos : null;
  } catch (_) {
    return null;
  }
}

function scheduleSave() {
  if (readerState.restoring) return;
  if (!readerState.bookId || !readerState.chapterUrl) return;
  if (readerState.saveTimer) window.clearTimeout(readerState.saveTimer);
  readerState.saveTimer = window.setTimeout(savePosition, 300);
}

function savePosition() {
  const scrollTop = qs("#reader-scroll").scrollTop;
  try {
    const data = JSON.parse(localStorage.getItem(READER_POS_KEY) || "{}");
    if (data && typeof data === "object") {
      data[readerState.bookId] = { url: readerState.chapterUrl, scrollTop: scrollTop };
      localStorage.setItem(READER_POS_KEY, JSON.stringify(data));
    }
  } catch (_) {}
}

document.addEventListener("DOMContentLoaded", initReader);
