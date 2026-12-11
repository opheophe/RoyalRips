"use strict";

// ---- task notifications -----------------------------------------------------
// Long-running server work publishes an event when it finishes. The browser
// polls /api/notifications, shows each new event as a toast, and keeps the
// recent history in the bell menu. Nothing here is page-specific: app.js is
// loaded by every page, so a result is still delivered after closing a dialog
// or navigating away from the page that started the task.

const JF_NOTIF_POLL_MS = 10000;
const JF_NOTIF_LAST_SEEN_KEY = "royalrips.notifications.lastSeen";
const JF_NOTIF_LAST_READ_KEY = "royalrips.notifications.lastRead";

const jfNotifState = {
  lastSeen: null,
  lastRead: null,
  unread: 0,
  unreadEvents: new Map(),
  checking: false,
  initialized: false,
  history: [],
  toastKeys: new Map(),
  shownIds: new Set(),
  panelOpen: false,
  detailOpen: false,
  detailFocus: null,
  enabled: true,
};

function jfNotifStored(key) {
  try {
    const raw = window.localStorage.getItem(key);
    if (raw === null || raw === "") return null;
    const value = Number(raw);
    return Number.isFinite(value) ? value : null;
  } catch (_) {
    return null;
  }
}

function jfNotifRemember(key, value) {
  try {
    window.localStorage.setItem(key, String(value));
  } catch (_) {
    /* private mode can reject storage; notifications still work this session */
  }
}

function jfNotifAgo(ts) {
  return ts ? fmtAgo(ts) : "";
}

function jfNotifKind(kind) {
  return ["success", "error", "warning", "info"].includes(kind) ? kind : "info";
}

function jfNotifIcon(kind) {
  if (kind === "success") return "✓";
  if (kind === "error") return "!";
  if (kind === "warning") return "!";
  return "i";
}

function jfNotifKindLabel(kind) {
  if (kind === "success") return "Success";
  if (kind === "error") return "Error";
  if (kind === "warning") return "Warning";
  return "Info";
}

// Severity is the worst of the notification kind and its detail lines. A
// success event with an ERROR line must not display as green.
const JF_NOTIF_SEVERITY_RANK = { info: 0, success: 1, warning: 2, error: 3 };
const JF_NOTIF_SEVERITY_NAMES = ["info", "success", "warning", "error"];
const JF_NOTIF_ERROR_LEVELS = ["ERROR", "CRITICAL", "FATAL", "EXCEPTION"];
const JF_NOTIF_WARNING_LEVELS = ["WARN", "WARNING"];

function jfNotifSeverityRank(event) {
  let rank = JF_NOTIF_SEVERITY_RANK[jfNotifKind(event && event.kind)] ?? 0;
  const details = Array.isArray(event && event.details) ? event.details : [];
  for (const line of details) {
    const level = String((line && line.level) || "").toUpperCase();
    if (JF_NOTIF_ERROR_LEVELS.includes(level)) rank = Math.max(rank, 3);
    else if (JF_NOTIF_WARNING_LEVELS.includes(level)) rank = Math.max(rank, 2);
  }
  return rank;
}

function jfNotifSeverity(event) {
  // The server annotates every stored event, including old history. Fall back
  // to the local rule for local toasts and pre-1.5.8 events.
  if (event && JF_NOTIF_SEVERITY_RANK[event.severity] !== undefined) {
    return event.severity;
  }
  return JF_NOTIF_SEVERITY_NAMES[jfNotifSeverityRank(event)] || "info";
}

function jfNotifWhen(ts) {
  const date = new Date(Number(ts) * 1000);
  if (isNaN(date.getTime())) return "";
  const p = (n) => String(n).padStart(2, "0");
  return date.getFullYear() + "-" + p(date.getMonth() + 1) + "-" + p(date.getDate()) +
         " " + p(date.getHours()) + ":" + p(date.getMinutes()) + ":" + p(date.getSeconds());
}

function jfNotifCounts(event) {
  const details = Array.isArray(event.details) ? event.details : null;
  const warnings = Number(event.warning_count || 0);
  const errors = Number(event.error_count || 0);
  const lines = Number(
    details ? details.length : (event.detail_count || 0),
  );
  return { lines: lines, warnings: warnings, errors: errors };
}

function jfNotifCountLabel(counts) {
  if (counts.errors && counts.warnings > counts.errors) {
    return counts.warnings + " warnings";
  }
  if (counts.errors) return counts.errors === 1 ? "1 error" : counts.errors + " errors";
  if (counts.warnings) {
    return counts.warnings === 1 ? "1 warning" : counts.warnings + " warnings";
  }
  return "";
}

function jfNotifHost() {
  let host = document.getElementById("jf-toasts");
  if (!host) {
    host = el("div", {
      id: "jf-toasts",
      class: "jf-toasts",
      role: "region",
      "aria-label": "Task notifications",
      "aria-live": "polite",
    });
    document.body.appendChild(host);
  }
  return host;
}

function jfNotify(options) {
  if (!jfNotifState.enabled) return null;
  const opts = typeof options === "string" ? { message: options } : (options || {});
  const rawKind = jfNotifKind(opts.kind);
  const id = opts.id === undefined || opts.id === null ? null : Number(opts.id);
  if (id !== null && jfNotifState.shownIds.has(id)) return null;
  const key = opts.key || (id !== null ? "id:" + id : null);
  if (key && jfNotifState.toastKeys.has(key)) return jfNotifState.toastKeys.get(key);

  // A notification must never open to an empty Details view. Server events
  // carry their own lines; a local toast falls back to its message/title.
  let details = Array.isArray(opts.details)
    ? opts.details.filter((line) => line && line.message)
    : [];
  if (!details.length && (opts.message || opts.title)) {
    details = [{
      level: rawKind === "error" ? "ERROR" : "INFO",
      message: String(opts.message || opts.title),
      ts: opts.ts || Date.now() / 1000,
    }];
  }
  const kind = jfNotifSeverity({
    kind: rawKind,
    details: details,
    severity: opts.severity,
  });

  const sticky = opts.sticky === undefined ? kind === "error" : !!opts.sticky;
  const timeout = sticky
    ? 0
    : (opts.timeout === undefined ? (kind === "warning" ? 10000 : 7000) : Number(opts.timeout));

  const toast = el("div", {
    class: "jf-toast jf-toast-" + kind,
    role: kind === "error" ? "alert" : "status",
    "data-kind": kind,
  });
  if (id !== null) toast.dataset.notificationId = String(id);

  toast.appendChild(el("div", {
    class: "jf-toast-icon",
    "aria-hidden": "true",
    text: jfNotifIcon(kind),
  }));

  const body = el("div", { class: "jf-toast-body" });
  body.appendChild(el("div", {
    class: "jf-toast-title",
    text: String(opts.title || (kind === "error" ? "Something went wrong" : "Task finished")),
  }));
  if (opts.message) {
    body.appendChild(el("div", { class: "jf-toast-message", text: String(opts.message) }));
  }

  const meta = el("div", { class: "jf-toast-meta" });
  if (opts.source) meta.appendChild(el("span", { text: String(opts.source) }));
  if (opts.ts) meta.appendChild(el("span", { text: jfNotifAgo(opts.ts) }));
  const counts = jfNotifCounts(opts);
  const countLabel = jfNotifCountLabel(counts);
  if (countLabel) meta.appendChild(el("span", { class: "jf-notif-flag", text: countLabel }));
  if (opts.url && opts.link_label) {
    const link = el("a", {
      class: "jf-toast-link",
      href: String(opts.url),
      text: String(opts.link_label),
    });
    link.addEventListener("click", (event) => event.stopPropagation());
    link.addEventListener("keydown", (event) => event.stopPropagation());
    meta.appendChild(link);
  }
  meta.appendChild(el("span", { class: "jf-notif-hint", text: "View details" }));
  body.appendChild(meta);
  toast.appendChild(body);

  let remaining = Number.isFinite(timeout) ? Math.max(0, timeout) : 7000;
  let timer = null;
  let started = 0;
  const dismiss = () => {
    if (timer) window.clearTimeout(timer);
    timer = null;
    toast.remove();
    if (key) jfNotifState.toastKeys.delete(key);
  };
  const arm = () => {
    if (!remaining || !toast.isConnected || document.hidden) return;
    started = Date.now();
    timer = window.setTimeout(dismiss, remaining);
  };
  toast._jfPause = () => {
    if (!timer) return;
    window.clearTimeout(timer);
    timer = null;
    remaining = Math.max(0, remaining - (Date.now() - started));
  };
  toast._jfResume = () => {
    if (!timer && remaining > 0 && !document.hidden) arm();
  };

  const close = el("button", {
    type: "button",
    class: "jf-toast-close",
    "aria-label": "Dismiss notification",
    title: "Dismiss",
    text: "×",
  });
  close.addEventListener("click", dismiss);
  toast.appendChild(close);

  const openDetails = (event) => {
    if (event) event.stopPropagation();
    dismiss();
    jfNotifOpenDetail(Object.assign({}, opts, { id: id, details: details }));
  };
  body.classList.add("jf-toast-open");
  body.tabIndex = 0;
  body.setAttribute("role", "button");
  body.setAttribute("aria-label", "View details: " + String(opts.title || "task"));
  body.addEventListener("click", openDetails);
  body.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      openDetails(event);
    }
  });

  if (key) jfNotifState.toastKeys.set(key, toast);
  if (id !== null) jfNotifState.shownIds.add(id);
  jfNotifHost().prepend(toast);
  arm();
  return toast;
}

// RoyalRips notifications carry a `page` instead of a URL; show it as a link.
function jfNotifNormalize(event) {
  if (!event || typeof event !== "object") return event;
  if (!event.url && event.page) {
    event.url = event.page;
    event.link_label = "Open";
  }
  return event;
}

function jfNotifyEvent(event) {
  event = jfNotifNormalize(event);
  if (!event || event.id === undefined || event.id === null) return null;
  return jfNotify({
    id: event.id,
    kind: event.kind,
    title: event.title,
    message: event.message,
    source: event.source,
    url: event.url,
    link_label: event.link_label,
    ts: event.ts,
    details: event.details,
    severity: event.severity,
    detail_count: event.detail_count,
    warning_count: event.warning_count,
    error_count: event.error_count,
  });
}

function jfNotifUnreadSeverity() {
  let rank = -1;
  for (const event of jfNotifState.unreadEvents.values()) {
    rank = Math.max(rank, jfNotifSeverityRank(event));
  }
  return rank < 0 ? "info" : JF_NOTIF_SEVERITY_NAMES[rank];
}

function jfNotifBadge() {
  const badge = document.getElementById("notif-badge");
  if (!badge) return;
  const count = Math.max(0, jfNotifState.unread);
  const severity = jfNotifUnreadSeverity();
  badge.hidden = count === 0;
  badge.textContent = count > 99 ? "99+" : String(count);
  badge.dataset.severity = severity;
  badge.className = "notif-badge" + (count ? " notif-badge-" + severity : "");
  const bell = document.getElementById("notif-bell");
  if (bell) {
    if (count) {
      bell.dataset.severity = severity;
    } else {
      delete bell.dataset.severity;
    }
    bell.setAttribute(
      "aria-label",
      count
        ? "Notifications (" + count + " unread, highest severity: " + severity + ")"
        : "Notifications",
    );
    bell.title = count
      ? count + " unread notification" + (count === 1 ? "" : "s") +
        " — highest severity: " + severity
      : "Notifications";
  }
}

function jfNotifRenderHistory() {
  const list = document.getElementById("notif-list");
  if (!list) return;
  list.innerHTML = "";
  if (!jfNotifState.history.length) {
    list.appendChild(el("div", {
      class: "notif-empty muted",
      text: "No notifications yet.",
    }));
    return;
  }
  [...jfNotifState.history].reverse().forEach((event) => {
    const kind = jfNotifSeverity(event);
    const item = el("div", {
      class: "notif-item notif-item-" + kind + " notif-item-clickable",
      tabindex: "0",
      role: "button",
      "aria-label": jfNotifKindLabel(kind) + ": " +
        String(event.title || "Notification") + ". View details.",
    });
    item.appendChild(el("span", { class: "notif-item-dot", "aria-hidden": "true" }));
    const body = el("div", { class: "notif-item-body" });
    body.appendChild(el("div", {
      class: "notif-item-title",
      text: String(event.title || "Notification"),
    }));
    if (event.message) {
      body.appendChild(el("div", { class: "notif-item-message", text: String(event.message) }));
    }
    const meta = el("div", { class: "notif-item-meta" });
    if (event.ts) meta.appendChild(el("span", { text: jfNotifAgo(event.ts) }));
    if (event.source) meta.appendChild(el("span", { text: String(event.source) }));
    const countLabel = jfNotifCountLabel(jfNotifCounts(event));
    if (countLabel) meta.appendChild(el("span", { class: "jf-notif-flag", text: countLabel }));
    if (event.url && event.link_label) {
      const link = el("a", {
        href: String(event.url),
        text: String(event.link_label),
      });
      link.addEventListener("click", (keyEvent) => keyEvent.stopPropagation());
      link.addEventListener("keydown", (keyEvent) => keyEvent.stopPropagation());
      meta.appendChild(link);
    }
    meta.appendChild(el("span", { class: "jf-notif-hint", text: "View details" }));
    if (meta.childNodes.length) body.appendChild(meta);
    item.appendChild(body);
    item.addEventListener("click", () => jfNotifOpenDetail(event));
    item.addEventListener("keydown", (keyEvent) => {
      if (keyEvent.key === "Enter" || keyEvent.key === " ") {
        keyEvent.preventDefault();
        jfNotifOpenDetail(event);
      }
    });
    list.appendChild(item);
  });
}

function jfNotifCloseDetail() {
  const dialog = document.getElementById("notif-detail");
  if (!dialog || dialog.hidden) return;
  dialog.hidden = true;
  jfNotifState.detailOpen = false;
  const previous = jfNotifState.detailFocus;
  jfNotifState.detailFocus = null;
  if (previous && typeof previous.focus === "function") previous.focus();
}

function jfNotifRenderDetail(event) {
  const dialog = document.getElementById("notif-detail");
  if (!dialog) return;
  const kind = jfNotifSeverity(event);
  dialog.dataset.kind = kind;

  const title = document.getElementById("notif-detail-title");
  if (title) title.textContent = String(event.title || "Notification");

  const dot = document.getElementById("notif-detail-dot");
  if (dot) dot.className = "notif-detail-dot notif-detail-dot-" + kind;

  const meta = document.getElementById("notif-detail-meta");
  if (meta) {
    meta.innerHTML = "";
    meta.appendChild(el("span", {
      class: "jf-notif-flag notif-kind-" + kind,
      text: jfNotifKindLabel(kind),
    }));
    if (event.source) meta.appendChild(el("span", { text: String(event.source) }));
    if (event.ts) meta.appendChild(el("span", { text: jfNotifWhen(event.ts) }));
    if (event.ts) meta.appendChild(el("span", { text: jfNotifAgo(event.ts) }));
    if (typeof event.duration === "number" && event.duration >= 0) {
      meta.appendChild(el("span", { text: "Took " + event.duration.toFixed(1) + "s" }));
    }
  }

  const message = document.getElementById("notif-detail-message");
  if (message) {
    message.textContent = String(event.message || "");
    message.hidden = !event.message;
  }

  let details = Array.isArray(event.details) ? event.details : [];
  if (!details.length && (event.message || event.title)) {
    details = [{
      level: kind === "error" ? "ERROR" : "INFO",
      message: String(event.message || event.title),
      ts: event.ts || Date.now() / 1000,
    }];
  }
  const section = document.getElementById("notif-detail-section");
  const log = document.getElementById("notif-detail-log");
  const countEl = document.getElementById("notif-detail-count");
  if (section) section.hidden = false;
  if (countEl) {
    countEl.textContent = details.length
      ? details.length + (details.length === 1 ? " line" : " lines")
      : "";
  }
  if (log) {
    log.innerHTML = "";
    if (!details.length) {
      log.appendChild(el("div", {
        class: "notif-detail-empty muted",
        text: "No log lines were recorded for this task.",
      }));
    } else {
      details.forEach((line) => {
        const level = String(line.level || "INFO").toUpperCase();
        const row = el("div", {
          class: "notif-log-line notif-log-" + level.toLowerCase(),
        });
        row.appendChild(el("span", {
          class: "notif-log-time",
          text: jfNotifWhen(line.ts),
        }));
        row.appendChild(el("span", { class: "notif-log-level", text: level }));
        row.appendChild(el("span", {
          class: "notif-log-message",
          text: String(line.message || ""),
        }));
        log.appendChild(row);
      });
    }
  }

  const actions = document.getElementById("notif-detail-actions");
  if (actions) {
    actions.innerHTML = "";
    if (event.url && event.link_label) {
      actions.appendChild(el("a", {
        class: "notif-detail-link",
        href: String(event.url),
        text: String(event.link_label),
      }));
    }
    const close = el("button", {
      type: "button",
      class: "notif-detail-close",
      text: "Close",
    });
    close.addEventListener("click", jfNotifCloseDetail);
    actions.appendChild(close);
  }
}

async function jfNotifOpenDetail(input) {
  let event = input && typeof input === "object" ? input : null;
  const id = event ? event.id : input;
  if (id !== undefined && id !== null && (!event || !Array.isArray(event.details))) {
    try {
      const data = await getJSON("/api/notifications/" + encodeURIComponent(id));
      if (data && data.ok && data.event) event = jfNotifNormalize(data.event);
    } catch (_) {
      /* the local copy below still shows what we already know */
    }
  }
  if (!event) return;
  const dialog = document.getElementById("notif-detail");
  if (!dialog) return;
  jfNotifSetPanel(false);
  jfNotifState.detailFocus = document.activeElement;
  jfNotifRenderDetail(event);
  dialog.hidden = false;
  jfNotifState.detailOpen = true;
  const close = document.getElementById("notif-detail-close");
  if (close) close.focus();
}

async function jfNotifFetchHistory(markRead) {
  try {
    const data = await getJSON("/api/notifications?limit=50");
    if (!data || !data.ok) return;
    jfNotifState.history = Array.isArray(data.events)
      ? data.events.map(jfNotifNormalize)
      : [];
    const latest = Number(data.latest || 0);
    if (markRead) {
      jfNotifState.lastSeen = Math.max(jfNotifState.lastSeen || 0, latest);
      jfNotifState.lastRead = latest;
      jfNotifState.unreadEvents.clear();
      jfNotifState.unread = 0;
      jfNotifRemember(JF_NOTIF_LAST_SEEN_KEY, jfNotifState.lastSeen);
      jfNotifRemember(JF_NOTIF_LAST_READ_KEY, jfNotifState.lastRead);
    } else {
      if (jfNotifState.lastRead === null) {
        jfNotifState.lastRead = jfNotifState.lastSeen || 0;
        jfNotifRemember(JF_NOTIF_LAST_READ_KEY, jfNotifState.lastRead);
      }
      // Count events the user has already been shown (or had waiting before
      // this page loaded) but has not opened the bell for yet. Events newer
      // than lastSeen are counted when the poller actually toasts them.
      const seen = jfNotifState.lastSeen === null ? Infinity : jfNotifState.lastSeen;
      jfNotifState.unreadEvents.clear();
      jfNotifState.history.forEach((event) => {
        const eventId = Number(event.id);
        if (
          Number.isFinite(eventId) &&
          eventId > (jfNotifState.lastRead || 0) &&
          eventId <= seen
        ) {
          jfNotifState.unreadEvents.set(eventId, event);
        }
      });
      jfNotifState.unread = jfNotifState.unreadEvents.size;
    }
    jfNotifRenderHistory();
    jfNotifBadge();
  } catch (_) {
    /* a failed history read must not break the page */
  }
}

async function jfNotifCheck() {
  if (!jfNotifState.initialized || jfNotifState.checking || document.hidden) return;
  jfNotifState.checking = true;
  try {
    const after = jfNotifState.lastSeen === null ? 0 : jfNotifState.lastSeen;
    const data = await getJSON(
      "/api/notifications?after=" + encodeURIComponent(after) + "&limit=50",
    );
    if (!data || !data.ok) return;
    const items = Array.isArray(data.events) ? data.events : [];
    // While the panel is open the user is already looking at the results, so
    // acknowledge new events instead of flashing a badge over the list.
    const panelOpen = jfNotifState.panelOpen;
    let lastFromItems = null;
    for (const event of items) {
      const eventId = Number(event.id);
      if (!Number.isFinite(eventId)) continue;
      jfNotifyEvent(event);
      if (!panelOpen && eventId > (jfNotifState.lastRead || 0)) {
        jfNotifState.unreadEvents.set(eventId, jfNotifNormalize(event));
      }
      lastFromItems = eventId;
    }

    let nextSeen = jfNotifState.lastSeen || 0;
    if (lastFromItems !== null) nextSeen = Math.max(nextSeen, lastFromItems);
    const more = items.length >= 50;
    if (!more) nextSeen = Math.max(nextSeen, Number(data.latest || 0));
    jfNotifState.lastSeen = nextSeen;
    jfNotifRemember(JF_NOTIF_LAST_SEEN_KEY, nextSeen);
    if (panelOpen) {
      jfNotifState.lastRead = Math.max(jfNotifState.lastRead || 0, nextSeen);
      jfNotifRemember(JF_NOTIF_LAST_READ_KEY, jfNotifState.lastRead);
      jfNotifState.unreadEvents.clear();
    }
    jfNotifState.unread = jfNotifState.unreadEvents.size;
    jfNotifBadge();
    if (panelOpen) jfNotifFetchHistory(true);

    // The API returns one page at a time. Drain the rest without skipping the
    // events that fell beyond the page when a lot of work finished at once.
    if (more && lastFromItems !== null) {
      window.setTimeout(() => { jfNotifCheck(); }, 250);
    }
  } catch (_) {
    /* polling is best-effort; the next tick retries */
  } finally {
    jfNotifState.checking = false;
  }
}

function jfNotifSetPanel(open) {
  const panel = document.getElementById("notif-panel");
  const bell = document.getElementById("notif-bell");
  if (!panel || !bell) return;
  jfNotifState.panelOpen = !!open;
  panel.hidden = !open;
  bell.setAttribute("aria-expanded", open ? "true" : "false");
  if (open) {
    // Opening the bell is the acknowledgement: clear the badge immediately,
    // then refresh the list and remember the newest id.
    jfNotifState.lastRead = Math.max(
      jfNotifState.lastRead || 0,
      jfNotifState.lastSeen || 0,
    );
    jfNotifState.unread = 0;
    jfNotifState.unreadEvents.clear();
    jfNotifRemember(JF_NOTIF_LAST_READ_KEY, jfNotifState.lastRead);
    jfNotifBadge();
    jfNotifFetchHistory(true);
  }
}

async function jfNotifInit() {
  if (jfNotifState.initialized) return;
  jfNotifState.initialized = true;

  // The Settings toggle hides the whole notification surface, not just the
  // bell: no polling, no toasts and no badge.
  try {
    const data = await getJSON("/api/settings");
    if (data && data.settings && data.settings.notifications === false) {
      jfNotifState.enabled = false;
      const bell = document.getElementById("notif-bell");
      if (bell) bell.hidden = true;
      return;
    }
  } catch (_) {
    /* fall back to the default enabled behaviour */
  }

  jfNotifState.lastSeen = jfNotifStored(JF_NOTIF_LAST_SEEN_KEY);
  jfNotifState.lastRead = jfNotifStored(JF_NOTIF_LAST_READ_KEY);

  const bell = document.getElementById("notif-bell");
  if (bell) {
    bell.addEventListener("click", (event) => {
      event.stopPropagation();
      jfNotifSetPanel(!jfNotifState.panelOpen);
    });
  }
  const panel = document.getElementById("notif-panel");
  if (panel) panel.addEventListener("click", (event) => event.stopPropagation());
  const panelClose = document.getElementById("notif-panel-close");
  if (panelClose) panelClose.addEventListener("click", () => jfNotifSetPanel(false));

  const dialog = document.getElementById("notif-detail");
  if (dialog) {
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) jfNotifCloseDetail();
    });
  }
  const detailClose = document.getElementById("notif-detail-close");
  if (detailClose) detailClose.addEventListener("click", jfNotifCloseDetail);

  document.addEventListener("click", () => {
    if (jfNotifState.panelOpen) jfNotifSetPanel(false);
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    if (jfNotifState.detailOpen) {
      jfNotifCloseDetail();
    } else if (jfNotifState.panelOpen) {
      jfNotifSetPanel(false);
    }
  });
  document.addEventListener("visibilitychange", () => {
    document.querySelectorAll(".jf-toast").forEach((toast) => {
      if (document.hidden) {
        if (toast._jfPause) toast._jfPause();
      } else if (toast._jfResume) {
        toast._jfResume();
      }
    });
    if (!document.hidden) jfNotifCheck();
  });

  window.setInterval(() => {
    if (!document.hidden) jfNotifCheck();
  }, JF_NOTIF_POLL_MS);

  if (jfNotifState.lastSeen === null) {
    // First visit with the bell: learn the current head and show the history
    // without replaying every old event as a toast.
    jfNotifFetchHistory(true);
  } else {
    if (jfNotifState.lastRead === null) {
      jfNotifState.lastRead = jfNotifState.lastSeen;
      jfNotifRemember(JF_NOTIF_LAST_READ_KEY, jfNotifState.lastRead);
    }
    jfNotifFetchHistory(false).then(() => jfNotifCheck());
  }
}

window.jfNotify = jfNotify;
window.jfNotifications = {
  notify: jfNotify,
  event: jfNotifyEvent,
  checkNow: jfNotifCheck,
  refresh: () => jfNotifFetchHistory(false),
  open: () => jfNotifSetPanel(true),
  detail: jfNotifOpenDetail,
};
