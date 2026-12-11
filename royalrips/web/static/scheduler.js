"use strict";

const schedulerState = {
  jobs: [],
  operations: [],
  books: [],
  timezone: "Europe/Stockholm",
};

const WEEKDAYS = [
  ["mon", "Monday"], ["tue", "Tuesday"], ["wed", "Wednesday"], ["thu", "Thursday"],
  ["fri", "Friday"], ["sat", "Saturday"], ["sun", "Sunday"],
];

function initScheduler() {
  qs("#schedule-add").addEventListener("click", () => openScheduleForm(null));
  loadSchedules();
}

async function loadSchedules() {
  try {
    const [data, settings] = await Promise.all([
      getJSON("/api/schedules"),
      getJSON("/api/settings"),
    ]);
    schedulerState.jobs = data.jobs || [];
    schedulerState.operations = data.operations || [];
    schedulerState.books = data.books || [];
    schedulerState.timezone = (settings.web && settings.web.timezone) || "UTC";
    renderOperations();
    renderSchedules();
  } catch (err) {
    showError(err);
  }
}

function renderOperations() {
  const host = qs("#operations-list");
  host.innerHTML = "";
  schedulerState.operations.forEach((operation) => {
    const item = el("div", { class: "operation-item" });
    item.appendChild(el("strong", { text: operation.label }));
    item.appendChild(el("p", { class: "muted", text: operation.description }));
    item.appendChild(el("span", { class: "operation-tag", text: operation.tab }));
    host.appendChild(item);
  });
}

function bookName(id) {
  const book = schedulerState.books.find((item) => item.id === id);
  return book ? (book.title || book.url) : "";
}

function scheduleText(job) {
  if (job.frequency === "launch") return "On launch";
  if (job.frequency === "minutes") return "Every " + job.interval + " minute" + (job.interval === 1 ? "" : "s");
  if (job.frequency === "hours") return "Every " + job.interval + " hour" + (job.interval === 1 ? "" : "s");
  const time = String(job.hour).padStart(2, "0") + ":" + String(job.minute).padStart(2, "0");
  if (job.frequency === "daily") return "Daily at " + time;
  const day = (WEEKDAYS.find((entry) => entry[0] === job.weekday) || ["", job.weekday])[1];
  return day + " at " + time;
}

function nextRunText(job) {
  if (!job.enabled) return "Disabled";
  if (job.frequency === "launch") return "At next launch";
  return job.next_run ? fmtDateTime(job.next_run) : "—";
}

function renderSchedules() {
  const body = qs("#schedules-body");
  body.innerHTML = "";
  qs("#schedules-empty").hidden = schedulerState.jobs.length > 0;

  schedulerState.jobs.forEach((job) => {
    const row = el("tr", { class: job.enabled ? "" : "row-disabled" });
    const operation = el("td");
    operation.appendChild(el("div", { class: "file-name", text: job.label }));
    operation.appendChild(el("div", { class: "file-sub", text: job.operation }));
    row.appendChild(operation);
    row.appendChild(el("td", { text: job.book_id ? bookName(job.book_id) || job.book_id : "—" }));
    row.appendChild(el("td", { class: "nowrap", text: scheduleText(job) }));
    row.appendChild(el("td", { class: "nowrap", text: nextRunText(job) }));

    const last = el("td");
    if (job.last_run) {
      const status = el("span", {
        class: "state-pill " + (job.last_status === "error" ? "state-missing" : "state-fetched"),
        text: job.last_status || "ok",
      });
      last.appendChild(status);
      last.appendChild(el("div", {
        class: "file-sub",
        text: fmtDateTime(job.last_run) + (job.last_duration !== null && job.last_duration !== undefined ? " · " + fmtDuration(job.last_duration) : ""),
      }));
      if (job.last_message) {
        last.appendChild(el("div", { class: "file-sub", text: job.last_message }));
      }
    } else {
      last.appendChild(el("span", { class: "muted", text: "Never" }));
    }
    row.appendChild(last);

    const actions = el("td", { class: "actions-cell" });
    actions.appendChild(miniButton("Run now", "btn-run", () => runNow(job)));
    actions.appendChild(miniButton("Edit", "btn-edit", () => openScheduleForm(job)));
    actions.appendChild(miniButton("Delete", "btn-danger", () => deleteSchedule(job)));
    row.appendChild(actions);
    body.appendChild(row);
  });
}

function miniButton(label, className, onClick) {
  const button = el("button", { type: "button", class: "mini " + className, text: label });
  button.addEventListener("click", onClick);
  return button;
}

function openScheduleForm(existing) {
  const operation = el("select");
  schedulerState.operations.forEach((item) => {
    operation.appendChild(el("option", { value: item.id, text: item.label }));
  });
  operation.value = existing ? existing.operation : (schedulerState.operations[0] || {}).id;

  const book = el("select");
  book.appendChild(el("option", { value: "", text: "Choose a book…" }));
  schedulerState.books.forEach((item) => {
    book.appendChild(el("option", {
      value: item.id,
      text: (item.author ? item.author + " — " : "") + (item.title || item.id),
    }));
  });
  book.value = existing ? existing.book_id : "";

  const frequency = el("select");
  [["minutes", "Every N minutes"], ["hours", "Every N hours"], ["daily", "Daily"], ["weekly", "Weekly"], ["launch", "On launch"]]
    .forEach(([value, label]) => frequency.appendChild(el("option", { value: value, text: label })));
  frequency.value = existing ? existing.frequency : "daily";

  const interval = el("input", { type: "number", min: "1", step: "1" });
  interval.value = existing ? existing.interval : 1;
  const hour = el("input", { type: "number", min: "0", max: "23", step: "1" });
  hour.value = existing ? existing.hour : 3;
  const minute = el("input", { type: "number", min: "0", max: "59", step: "1" });
  minute.value = existing ? existing.minute : 0;

  const weekday = el("select");
  WEEKDAYS.forEach(([value, label]) => weekday.appendChild(el("option", { value: value, text: label })));
  weekday.value = existing ? existing.weekday : "mon";

  const enabled = el("input", { type: "checkbox" });
  enabled.checked = existing ? !!existing.enabled : true;

  const intervalField = field("Interval", interval);
  const hourField = field("Hour", hour);
  const minuteField = field("Minute", minute);
  const weekdayField = field("Weekday", weekday);
  const bookField = field("Book", book);

  function syncFields() {
    const needsBook = (schedulerState.operations.find((item) => item.id === operation.value) || {}).needs_book;
    bookField.hidden = !needsBook;
    const freq = frequency.value;
    intervalField.hidden = !(freq === "minutes" || freq === "hours");
    hourField.hidden = !(freq === "daily" || freq === "weekly");
    minuteField.hidden = !(freq === "daily" || freq === "weekly");
    weekdayField.hidden = freq !== "weekly";
  }
  operation.addEventListener("change", syncFields);
  frequency.addEventListener("change", syncFields);
  syncFields();

  const form = el("div", { class: "modal-form" });
  form.appendChild(field("Operation", operation));
  form.appendChild(bookField);
  form.appendChild(field("Frequency", frequency));
  form.appendChild(el("div", { class: "form-grid" }, [intervalField, weekdayField, hourField, minuteField]));
  const enabledRow = el("label", { class: "check-row" });
  enabledRow.appendChild(enabled);
  enabledRow.appendChild(el("span", { text: "Enabled" }));
  form.appendChild(enabledRow);

  openModal({
    title: existing ? "Edit schedule" : "Add schedule",
    body: form,
    actions: [
      { label: "Cancel" },
      {
        label: existing ? "Save" : "Add schedule",
        class: "primary",
        onClick: async (dialog, actionButton) => {
          const payload = {
            operation: operation.value,
            book_id: book.value,
            frequency: frequency.value,
            interval: Number(interval.value || 1),
            hour: Number(hour.value || 0),
            minute: Number(minute.value || 0),
            weekday: weekday.value,
            enabled: enabled.checked,
          };
          setBusy(actionButton, true, "Saving…");
          try {
            if (existing) {
              await sendJSON("/api/schedules/" + encodeURIComponent(existing.id), "PUT", payload);
            } else {
              await sendJSON("/api/schedules", "POST", payload);
            }
            toast("success", existing ? "Schedule saved" : "Schedule added", operation.options[operation.selectedIndex].text);
            dialog.close();
            await loadSchedules();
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

function field(label, input) {
  return el("label", { class: "field" }, [el("span", { text: label }), input]);
}

async function runNow(job) {
  try {
    await sendJSON("/api/schedules/" + encodeURIComponent(job.id) + "/run", "POST", {});
    toast("info", "Schedule started", job.label);
    window.setTimeout(loadSchedules, 1500);
  } catch (err) {
    showError(err);
  }
}

async function deleteSchedule(job) {
  const ok = await confirmDialog(
    "Delete schedule",
    "Delete the schedule “" + job.label + "”? The operation itself keeps working from its tab.",
    { confirmLabel: "Delete", danger: true },
  );
  if (!ok) return;
  try {
    const data = await requestJSON("/api/schedules/" + encodeURIComponent(job.id), { method: "DELETE" });
    showEvent(data, "success", "Schedule deleted", job.label);
    await loadSchedules();
  } catch (err) {
    showError(err);
  }
}

document.addEventListener("DOMContentLoaded", initScheduler);
