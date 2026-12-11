"use strict";

// Shared browser helpers. Every page loads this before its own script.

window.addEventListener("unhandledrejection", (e) => {
  const r = e.reason;
  const msg = String((r && r.message) || r || "");
  if (r && (r.name === "AbortError" || /networkerror/i.test(msg))) {
    e.preventDefault();
  }
});

function el(tag, attrs, children) {
  const node = document.createElement(tag);
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (k === "class") node.className = v;
      else if (k === "text") node.textContent = v;
      else if (k === "html") node.innerHTML = v;
      else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
      else if (v !== null && v !== undefined && v !== false) node.setAttribute(k, v);
    }
  }
  (children || []).forEach((c) => c && node.appendChild(c));
  return node;
}

function qs(selector, root) {
  return (root || document).querySelector(selector);
}

function qsa(selector, root) {
  return Array.from((root || document).querySelectorAll(selector));
}

function escapeHtml(value) {
  return String(value === null || value === undefined ? "" : value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

async function requestJSON(url, opts) {
  const resp = await fetch(url, opts);
  if (resp.status === 401) {
    window.location.href = "/login";
    throw new Error("Not authenticated");
  }
  const type = resp.headers.get("content-type") || "";
  let data;
  if (type.includes("application/json")) {
    data = await resp.json();
  } else {
    data = { error: await resp.text() };
  }
  if (!resp.ok) {
    const message = data.detail || data.error || "HTTP " + resp.status;
    const error = new Error(typeof message === "string" ? message : JSON.stringify(message));
    error.status = resp.status;
    error.data = data;
    throw error;
  }
  return data;
}

function getJSON(url) {
  return requestJSON(url);
}

function sendJSON(url, method, body) {
  return requestJSON(url, {
    method: method || "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
}

function postForm(url, data) {
  return requestJSON(url, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams(data || {}).toString(),
  });
}

function fmtAgo(ts) {
  if (!ts) return "never";
  const seconds = ts > 1e12 ? ts / 1000 : ts;
  const d = Math.max(0, Math.round(Date.now() / 1000 - seconds));
  if (d < 60) return d + "s ago";
  const m = Math.floor(d / 60);
  if (m < 60) return m + "m ago";
  const h = Math.floor(m / 60);
  if (h < 24) return h + "h ago";
  return Math.floor(h / 24) + "d ago";
}

function fmtDate(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return "—";
  const p = (n) => String(n).padStart(2, "0");
  return (
    d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate())
  );
}

function fmtDateTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return "—";
  const p = (n) => String(n).padStart(2, "0");
  return fmtDate(iso) + " " + p(d.getHours()) + ":" + p(d.getMinutes());
}

function fmtBytes(bytes) {
  const value = Number(bytes || 0);
  if (value < 1024) return value + " B";
  if (value < 1024 * 1024) return (value / 1024).toFixed(1) + " KB";
  if (value < 1024 * 1024 * 1024) return (value / 1024 / 1024).toFixed(1) + " MB";
  return (value / 1024 / 1024 / 1024).toFixed(2) + " GB";
}

function fmtDuration(seconds) {
  if (seconds === null || seconds === undefined) return "—";
  const s = Math.max(0, Number(seconds));
  if (s < 1) return "<1s";
  const t = Math.round(s);
  if (t < 60) return t + "s";
  const m = Math.floor(t / 60);
  if (m < 60) return m + "m " + (t % 60) + "s";
  return Math.floor(m / 60) + "h " + (m % 60) + "m";
}

function fmtEta(seconds) {
  if (seconds === null || seconds === undefined) return "";
  return "ETA " + fmtDuration(seconds);
}

function debounce(fn, wait) {
  let timer = null;
  return function (...args) {
    clearTimeout(timer);
    timer = setTimeout(() => fn.apply(this, args), wait || 250);
  };
}

function statusClass(status) {
  const value = String(status || "").toLowerCase();
  if (value === "active") return "status-active";
  if (value === "complete") return "status-complete";
  if (value === "inactive") return "status-inactive";
  return "status-active";
}

function statusPill(status) {
  return el("span", {
    class: "status-pill " + statusClass(status),
    text: status || "Active",
  });
}

function badgePill(badge) {
  const value = String(badge || "");
  const extra = value.toLowerCase() === "deleted" ? " badge-deleted" : "";
  return el("span", {
    class: "badge-chip" + extra,
    text: value,
  });
}

function chapterClass(chapter) {
  if (chapter.hidden) return "chapter-hidden";
  if (chapter.fetched || chapter.has_html) return "chapter-fetched";
  return "chapter-unfetched";
}

function debounceInput(id, fn, wait) {
  const node = document.getElementById(id);
  if (!node) return;
  node.addEventListener("input", debounce(fn, wait));
}

function toast(kind, title, message, details) {
  if (typeof jfNotify === "function") {
    jfNotify({ kind: kind, title: title, message: message, details: details });
  } else if (window.console) {
    console.log(kind + ": " + title + (message ? " — " + message : ""));
  }
}

// Show the server-published event (with its Details lines) when an endpoint
// returns one, falling back to a local toast for older responses.
function showEvent(data, kind, title, message) {
  const event = data && data.notification;
  if (event && window.jfNotifications && typeof window.jfNotifications.event === "function") {
    window.jfNotifications.event(event);
    return;
  }
  toast(kind, title, message);
}

// Click-to-sort helpers shared by the Books and Chapters tables.
// The first click adds the column ascending, the second flips it descending
// and the third removes it. Re-clicking an active column also makes it the
// highest-priority sort key.
function cycleSortState(sorts, key) {
  const list = Array.isArray(sorts) ? sorts.filter((item) => item && item.key) : [];
  const index = list.findIndex((item) => item.key === key);
  if (index < 0) return [{ key: key, dir: "asc" }].concat(list);
  if (list[index].dir !== "desc") {
    return [{ key: key, dir: "desc" }].concat(list.filter((item) => item.key !== key));
  }
  return list.filter((item) => item.key !== key);
}

function renderSortHeaders(root, sorts) {
  const list = Array.isArray(sorts) ? sorts : [];
  qsa("th.sortable", root || document).forEach((th) => {
    const key = th.dataset.sort;
    if (!th.dataset.label) th.dataset.label = th.textContent.trim();
    const index = list.findIndex((item) => item.key === key);
    th.textContent = th.dataset.label;
    th.classList.toggle("sorted", index >= 0);
    if (index >= 0) {
      th.appendChild(el("span", {
        class: "sort-indicator",
        text: list[index].dir === "desc" ? "↓" : "↑",
      }));
      if (list.length > 1) {
        th.appendChild(el("span", { class: "sort-priority", text: String(index + 1) }));
      }
      th.setAttribute("aria-sort", list[index].dir === "desc" ? "descending" : "ascending");
    } else {
      th.setAttribute("aria-sort", "none");
    }
  });
}

function bindSortHeaders(root, getSorts, setSorts, onChange) {
  qsa("th.sortable", root || document).forEach((th) => {
    th.addEventListener("click", () => {
      const next = cycleSortState(getSorts(), th.dataset.sort);
      setSorts(next);
      renderSortHeaders(root, next);
      if (typeof onChange === "function") onChange(next);
    });
  });
}

function highlightNav() {
  const path = window.location.pathname.replace(/\/$/, "");
  qsa(".topbar nav a").forEach((a) => {
    const href = (a.getAttribute("href") || "").replace(/\/$/, "");
    if (href && (path === href || (href !== "/" && path.startsWith(href)))) {
      a.classList.add("active");
    }
  });
}

document.addEventListener("DOMContentLoaded", highlightNav);
