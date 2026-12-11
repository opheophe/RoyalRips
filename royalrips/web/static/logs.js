"use strict";

const logsState = {
  groups: {},
  current: "",
};

function initLogs() {
  qs("#logs-refresh").addEventListener("click", () => loadLogs(true));
  qs("#log-delete").addEventListener("click", deleteCurrent);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) loadLogs(false);
  });
  loadLogs(true);
}

async function loadLogs(keepCurrent) {
  try {
    const data = await getJSON("/api/logs");
    logsState.groups = data.groups || {};
    renderGroups();
    const names = allNames();
    if (!names.length) {
      showEmpty();
      return;
    }
    if (!keepCurrent || !names.includes(logsState.current)) {
      await loadLog(names[0]);
    }
  } catch (err) {
    showError(err);
  }
}

function allNames() {
  return Object.values(logsState.groups).flat().map((entry) => entry.name);
}

function renderGroups() {
  const host = qs("#log-groups");
  host.innerHTML = "";
  const groups = Object.keys(logsState.groups).sort();
  qs("#logs-empty").hidden = groups.length > 0;
  groups.forEach((group) => {
    const section = el("div", { class: "log-group" });
    section.appendChild(el("div", { class: "log-group-title", text: group }));
    logsState.groups[group].forEach((entry) => {
      const button = el("button", {
        type: "button",
        class: "file-item" + (entry.name === logsState.current ? " active" : ""),
      });
      button.appendChild(el("span", { class: "file-name", text: entry.name }));
      button.appendChild(el("span", { class: "file-sub", text: fmtBytes(entry.size) + " · " + entry.modified.replace("T", " ") }));
      button.addEventListener("click", () => loadLog(entry.name));
      section.appendChild(button);
    });
    host.appendChild(section);
  });
}

async function loadLog(name) {
  logsState.current = name;
  qsa("#log-groups .file-item").forEach((button) => {
    button.classList.toggle("active", button.querySelector(".file-name").textContent === name);
  });
  qs("#log-name").textContent = name;
  qs("#log-content").textContent = "Loading…";
  const download = qs("#log-download");
  download.href = "/api/logs/" + encodeURIComponent(name) + "/download";
  download.hidden = false;
  qs("#log-delete").disabled = false;
  try {
    const data = await getJSON("/api/logs/" + encodeURIComponent(name));
    qs("#log-content").textContent = data.content || "";
    qs("#log-content").scrollTop = qs("#log-content").scrollHeight;
    const entry = Object.values(logsState.groups).flat().find((item) => item.name === name);
    qs("#log-meta").textContent = entry
      ? fmtBytes(entry.size) + " · " + entry.modified.replace("T", " ")
      : "";
  } catch (err) {
    qs("#log-content").textContent = "Could not read this log: " + err.message;
  }
}

async function deleteCurrent() {
  const name = logsState.current;
  if (!name) return;
  const ok = await confirmDialog(
    "Delete log",
    "Delete " + name + " permanently?",
    { confirmLabel: "Delete", danger: true },
  );
  if (!ok) return;
  try {
    const data = await requestJSON("/api/logs/" + encodeURIComponent(name), { method: "DELETE" });
    showEvent(data, "success", "Log deleted", name);
    logsState.current = "";
    await loadLogs(false);
  } catch (err) {
    showError(err);
  }
}

function showEmpty() {
  qs("#log-groups").innerHTML = "";
  qs("#logs-empty").hidden = false;
  qs("#log-name").textContent = "No file selected";
  qs("#log-meta").textContent = "";
  qs("#log-content").textContent = "No log files yet.";
  qs("#log-download").hidden = true;
  qs("#log-delete").disabled = true;
  logsState.current = "";
}

document.addEventListener("DOMContentLoaded", initLogs);
