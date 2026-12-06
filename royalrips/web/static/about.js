"use strict";

function initAbout() {
  qs("#update-check").addEventListener("click", checkUpdates);
  loadAbout();
}

async function loadAbout() {
  try {
    const data = await getJSON("/api/about");
    renderAbout(data);
  } catch (err) {
    showError(err);
  }
}

function renderAbout(data) {
  qs("#about-version").textContent = "v" + (data.current || "dev");
  qs("#about-build").textContent = data.build_time
    ? "Built " + data.build_time.replace("T", " ")
    : "Source checkout";
  if (data.repo) qs("#about-repo").href = data.repo;
  if (data.releases) qs("#about-releases").href = data.releases;
  renderLatest(data.latest || {});
  renderChangelog(data.changelog || []);
}

function renderLatest(latest) {
  const status = qs("#update-status");
  const release = qs("#update-release");
  release.innerHTML = "";
  if (latest && latest.error) {
    status.textContent = "Could not check GitHub for updates.";
    status.className = "update-status error";
    release.hidden = true;
    return;
  }
  if (!latest || !latest.latest) {
    status.textContent = "No releases published yet.";
    status.className = "update-status muted";
    release.hidden = true;
    return;
  }
  if (latest.update_available) {
    status.textContent = "Update available: v" + latest.latest + " (running v" + latest.current + ")";
    status.className = "update-status warn";
  } else {
    status.textContent = "Up to date: v" + latest.current + " is the latest release.";
    status.className = "update-status ok";
  }
  if (latest.name || latest.published) {
    const head = el("div", { class: "release-head" });
    if (latest.name) head.appendChild(el("strong", { text: latest.name }));
    if (latest.published) head.appendChild(el("span", { class: "muted", text: fmtDateTime(latest.published) }));
    if (latest.url) {
      head.appendChild(el("a", { href: latest.url, target: "_blank", rel: "noopener", text: "Open release" }));
    }
    release.appendChild(head);
  }
  if (latest.body) {
    release.appendChild(el("pre", { class: "release-body", text: latest.body }));
  }
  release.hidden = false;
}

function renderChangelog(entries) {
  const host = qs("#changelog");
  host.innerHTML = "";
  if (!entries.length) {
    host.appendChild(el("p", { class: "muted empty-note", text: "No tagged releases yet." }));
    return;
  }
  entries.forEach((entry) => {
    const section = el("div", { class: "changelog-entry" });
    const head = el("div", { class: "changelog-head" });
    head.appendChild(el("strong", { text: "v" + entry.version }));
    if (entry.date) head.appendChild(el("span", { class: "muted", text: fmtDateTime(entry.date) }));
    section.appendChild(head);
    const list = el("ul", { class: "changelog-changes" });
    (entry.changes || []).forEach((change) => {
      const item = el("li");
      if (change.sha) item.appendChild(el("code", { text: change.sha }));
      item.appendChild(el("span", { text: change.subject }));
      list.appendChild(item);
    });
    if (!(entry.changes || []).length) {
      list.appendChild(el("li", { class: "muted", text: "No commit list." }));
    }
    section.appendChild(list);
    host.appendChild(section);
  });
}

async function checkUpdates() {
  const button = qs("#update-check");
  setBusy(button, true, "Checking…");
  try {
    const data = await sendJSON("/api/about/check", "POST", {});
    renderLatest(data.latest || {});
    renderChangelog(data.changelog || []);
    if (data.latest && data.latest.update_available) {
      toast("info", "Update available", "v" + data.latest.latest + " is ready.");
    } else if (data.latest && data.latest.ok) {
      toast("success", "Up to date", "v" + data.latest.current + " is the latest release.");
    } else {
      toast("warning", "Could not check", (data.latest && data.latest.error) || "GitHub did not answer.");
    }
  } catch (err) {
    showError(err);
  } finally {
    setBusy(button, false);
  }
}

document.addEventListener("DOMContentLoaded", initAbout);
