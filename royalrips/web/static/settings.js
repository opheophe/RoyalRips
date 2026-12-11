"use strict";

function initSettings() {
  qs("#settings-form").addEventListener("submit", saveSettings);
  qs("#username-form").addEventListener("submit", changeUsername);
  qs("#password-form").addEventListener("submit", changePassword);
  qs("#backup-now").addEventListener("click", createBackup);
  qs("#backup-import").addEventListener("click", () => qs("#backup-import-file").click());
  qs("#backup-import-file").addEventListener("change", importBackup);
  loadSettings();
}

async function loadSettings() {
  try {
    const data = await getJSON("/api/settings");
    applySettings(data);
  } catch (err) {
    showError(err);
  }
}

function applySettings(data) {
  const settings = data.settings || {};
  qs("#set-delay").value = settings.delay;
  qs("#set-rpm").value = settings.requests_per_minute;
  qs("#set-rows").value = settings.rows_per_page;
  qs("#set-timezone").value = settings.timezone || "";
  qs("#set-notifications").checked = !!settings.notifications;
  qs("#set-see-hidden").checked = !!settings.see_hidden;
  qs("#set-show-preview").checked = !!settings.show_preview;
  qs("#set-backup-keep").value = settings.backup_keep;

  qs("#account-username").value = (data.web && data.web.username) || "";

  const storage = qs("#storage-info");
  storage.innerHTML = "";
  storage.appendChild(kvRow("Data folder", data.data_dir));
  storage.appendChild(kvRow("Library folder", data.books_dir));
  storage.appendChild(kvRow("Books", data.books));
  storage.appendChild(kvRow("Chapters", data.chapters));
  storage.appendChild(kvRow("Library size", fmtBytes(data.disk_usage)));

  qs("#backup-last").textContent = data.last_backup
    ? "Last backup: " + data.last_backup.replace("T", " ")
    : "No backups yet.";
  renderBackups(data.backups || []);
}

function kvRow(label, value) {
  const row = el("div", { class: "kv-row" });
  row.appendChild(el("span", { class: "k", text: label }));
  row.appendChild(el("span", { class: "v", text: String(value === null || value === undefined ? "—" : value) }));
  return row;
}

function renderBackups(backups) {
  const host = qs("#backup-list");
  host.innerHTML = "";
  if (!backups.length) {
    host.appendChild(el("p", { class: "muted empty-note", text: "No backup archives." }));
    return;
  }
  backups.forEach((backup) => {
    const row = el("div", { class: "backup-row" });
    const info = el("div", { class: "backup-info" });
    info.appendChild(el("span", { class: "file-name", text: backup.name }));
    info.appendChild(el("span", {
      class: "file-sub",
      text: fmtBytes(backup.size) + " · " + new Date(backup.modified * 1000).toLocaleString(),
    }));
    row.appendChild(info);
    const actions = el("div", { class: "backup-actions" });
    actions.appendChild(el("a", {
      class: "btn mini",
      href: "/api/settings/backup/" + encodeURIComponent(backup.name) + "/download",
      text: "Download backup",
    }));
    const del = el("button", { type: "button", class: "mini btn-danger", text: "Delete" });
    del.addEventListener("click", () => deleteBackup(backup.name));
    actions.appendChild(del);
    row.appendChild(actions);
    host.appendChild(row);
  });
}

async function saveSettings(event) {
  event.preventDefault();
  const button = qs("#settings-save");
  setBusy(button, true, "Saving…");
  try {
    const payload = {
      delay: Number(qs("#set-delay").value || 0),
      requests_per_minute: Number(qs("#set-rpm").value || 0),
      rows_per_page: Number(qs("#set-rows").value || 100),
      timezone: qs("#set-timezone").value.trim(),
      notifications: qs("#set-notifications").checked,
      see_hidden: qs("#set-see-hidden").checked,
      show_preview: qs("#set-show-preview").checked,
      backup_keep: Number(qs("#set-backup-keep").value || 1),
    };
    await sendJSON("/api/settings", "PUT", payload);
    toast("success", "Settings saved", "The new options are active.");
    await loadSettings();
  } catch (err) {
    showError(err);
  } finally {
    setBusy(button, false);
  }
}

async function changeUsername(event) {
  event.preventDefault();
  const username = qs("#account-username").value.trim();
  const password = qs("#username-password").value;
  if (!username) {
    toast("warning", "Username required", "Enter a username.");
    return;
  }
  try {
    const data = await sendJSON("/api/settings/username", "POST", {
      username: username,
      password: password,
    });
    qs("#username-password").value = "";
    qs("#account-username").value = data.username;
    toast("success", "Username changed", data.username);
  } catch (err) {
    showError(err);
  }
}

async function changePassword(event) {
  event.preventDefault();
  const current = qs("#password-current").value;
  const next = qs("#password-new").value;
  const confirm = qs("#password-confirm").value;
  if (next.length < 8) {
    toast("warning", "Password too short", "Use at least 8 characters.");
    return;
  }
  if (next !== confirm) {
    toast("warning", "Passwords do not match", "The new passwords must be the same.");
    return;
  }
  try {
    await sendJSON("/api/settings/password", "POST", {
      current: current,
      new: next,
      confirm: confirm,
    });
    qs("#password-current").value = "";
    qs("#password-new").value = "";
    qs("#password-confirm").value = "";
    toast("success", "Password changed", "Use the new password next time you sign in.");
  } catch (err) {
    showError(err);
  }
}

async function createBackup() {
  const button = qs("#backup-now");
  setBusy(button, true, "Backing up…");
  try {
    const data = await sendJSON("/api/settings/backup", "POST", {});
    showEvent(data, "success", "Backup created", data.name);
    renderBackups(data.backups || []);
    await loadSettings();
  } catch (err) {
    showError(err);
  } finally {
    setBusy(button, false);
  }
}

async function deleteBackup(name) {
  const ok = await confirmDialog(
    "Delete backup",
    "Delete " + name + " permanently?",
    { confirmLabel: "Delete", danger: true },
  );
  if (!ok) return;
  try {
    const data = await requestJSON("/api/settings/backup/" + encodeURIComponent(name), { method: "DELETE" });
    showEvent(data, "success", "Backup deleted", name);
    renderBackups(data.backups || []);
    await loadSettings();
  } catch (err) {
    showError(err);
  }
}

async function importBackup() {
  const input = qs("#backup-import-file");
  const file = input.files && input.files[0];
  if (!file) return;
  const ok = await confirmDialog(
    "Import backup",
    "Importing " + file.name + " will replace the current library, settings and schedules. Continue?",
    { confirmLabel: "Import", danger: true },
  );
  if (!ok) {
    input.value = "";
    return;
  }
  const button = qs("#backup-import");
  setBusy(button, true, "Importing…");
  try {
    const form = new FormData();
    form.append("file", file);
    const data = await requestJSON("/api/settings/import", { method: "POST", body: form });
    showEvent(data, "success", "Backup imported", data.name + " restored " + data.imported + " files.");
    await loadSettings();
  } catch (err) {
    showError(err);
  } finally {
    setBusy(button, false);
    input.value = "";
  }
}

document.addEventListener("DOMContentLoaded", initSettings);
