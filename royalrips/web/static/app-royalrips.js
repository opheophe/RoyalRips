"use strict";

// Shared RoyalRips page helpers: dialogs, progress and small formatting.

const modalStack = [];

function openModal(options) {
  const opts = options || {};
  const root = document.getElementById("modal-root");
  if (!root) return null;

  const back = el("div", { class: "modal-back" });
  const box = el("div", { class: "modal-card" + (opts.wide ? " modal-wide" : "") });
  const head = el("div", { class: "modal-head" });
  const title = el("h2", { text: opts.title || "" });
  const closeButton = el("button", {
    type: "button",
    class: "modal-x",
    "aria-label": "Close dialog",
    title: "Close",
    text: "×",
  });
  head.appendChild(title);
  head.appendChild(closeButton);

  const body = el("div", { class: "modal-body" });
  if (typeof opts.body === "string") {
    body.innerHTML = opts.body;
  } else if (opts.body) {
    body.appendChild(opts.body);
  }

  const foot = el("div", { class: "modal-foot" });
  let closed = false;
  const handle = {
    close: () => {
      if (closed) return;
      closed = true;
      const index = modalStack.indexOf(handle);
      if (index !== -1) modalStack.splice(index, 1);
      back.remove();
      if (!modalStack.length) document.body.classList.remove("modal-open");
      if (opts.onClose) opts.onClose();
    },
    body,
    box,
    title,
    foot,
  };

  const actions = opts.actions || [{ label: "Close" }];
  actions.forEach((action) => {
    if (!action) return;
    const button = el("button", {
      type: action.submit ? "submit" : "button",
      class: action.class || "",
      text: action.label || "OK",
    });
    button.disabled = !!action.disabled;
    button.addEventListener("click", async () => {
      if (action.onClick) {
        button.disabled = true;
        try {
          const keep = await action.onClick(handle, button);
          if (keep !== false) handle.close();
        } catch (err) {
          showError(err);
        } finally {
          button.disabled = false;
        }
      } else {
        handle.close();
      }
    });
    foot.appendChild(button);
  });

  box.appendChild(head);
  box.appendChild(body);
  box.appendChild(foot);
  back.appendChild(box);
  root.appendChild(back);
  document.body.classList.add("modal-open");
  modalStack.push(handle);
  closeButton.addEventListener("click", handle.close);
  back.addEventListener("click", (event) => {
    if (event.target === back) handle.close();
  });

  const first = box.querySelector("input, select, textarea, button.primary");
  if (first) window.setTimeout(() => first.focus(), 20);
  return handle;
}

document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || !modalStack.length) return;
  modalStack[modalStack.length - 1].close();
});

function confirmDialog(title, message, options) {
  const opts = options || {};
  return new Promise((resolve) => {
    let answered = false;
    const finish = (value) => {
      if (answered) return;
      answered = true;
      resolve(value);
    };
    openModal({
      title: title,
      body: el("p", { class: "modal-text", text: message }),
      onClose: () => finish(false),
      actions: [
        { label: opts.cancelLabel || "Cancel", onClick: () => finish(false) },
        {
          label: opts.confirmLabel || "Confirm",
          class: opts.danger ? "btn-danger" : "primary",
          onClick: () => finish(true),
        },
      ],
    });
  });
}

function promptDialog(title, label, value, options) {
  const opts = options || {};
  return new Promise((resolve) => {
    let answered = false;
    const finish = (value) => {
      if (answered) return;
      answered = true;
      resolve(value);
    };
    const input = el("input", { type: "text", class: "modal-input" });
    input.value = value || "";
    const body = el("div", { class: "modal-form" });
    body.appendChild(el("label", { class: "field" }, [el("span", { text: label }), input]));
    if (opts.hint) body.appendChild(el("p", { class: "hint", text: opts.hint }));

    const handle = openModal({
      title: title,
      body: body,
      onClose: () => finish(null),
      actions: [
        { label: "Cancel", onClick: () => finish(null) },
        {
          label: opts.confirmLabel || "Save",
          class: "primary",
          onClick: () => {
            const text = input.value.trim();
            if (!text && !opts.allowEmpty) {
              input.focus();
              return false;
            }
            finish(text);
            return undefined;
          },
        },
      ],
    });
    if (handle) {
      input.addEventListener("keydown", (event) => {
        if (event.key !== "Enter") return;
        event.preventDefault();
        const text = input.value.trim();
        if (!text && !opts.allowEmpty) {
          input.focus();
          return;
        }
        finish(text);
        handle.close();
      });
    }
  });
}

function showError(err) {
  if (err && err.data && err.data.notification && window.jfNotifications &&
      typeof window.jfNotifications.event === "function") {
    window.jfNotifications.event(err.data.notification);
    return;
  }
  const message = err && err.message ? err.message : String(err || "Something went wrong");
  toast("error", "Something went wrong", message);
}

function setBusy(button, busy, busyLabel) {
  if (!button) return;
  if (busy) {
    button.dataset.label = button.textContent;
    button.textContent = busyLabel || "Working…";
    button.disabled = true;
  } else {
    button.textContent = button.dataset.label || button.textContent;
    button.disabled = false;
  }
}

// Poll one background job and report progress. Returns a stop function.
function pollJob(jobId, handlers) {
  const opts = handlers || {};
  let stopped = false;
  let timer = null;

  const tick = async () => {
    if (stopped) return;
    let job;
    try {
      const data = await getJSON("/api/jobs/" + encodeURIComponent(jobId));
      job = data.job;
    } catch (err) {
      if (opts.onError) opts.onError(err);
      return;
    }
    if (opts.onUpdate) opts.onUpdate(job);
    if (job.status === "running") {
      timer = window.setTimeout(tick, 900);
    } else if (opts.onDone) {
      opts.onDone(job);
    }
  };
  tick();
  return () => {
    stopped = true;
    if (timer) window.clearTimeout(timer);
  };
}

function jobPercent(job) {
  if (!job || !job.total) return 0;
  return Math.max(0, Math.min(100, Math.round((Number(job.current || 0) / Number(job.total)) * 100)));
}

function jobSummary(job) {
  if (!job) return "";
  const parts = [];
  if (job.phase) parts.push(job.phase);
  if (job.total) parts.push((job.current || 0) + " / " + job.total);
  if (job.label) parts.push(job.label);
  if (job.detail) parts.push(job.detail);
  return parts.join(" · ");
}

function resumeActiveJob(onUpdate, onDone, onResume) {
  getJSON("/api/jobs")
    .then((data) => {
      const jobs = (data.jobs || []).filter((job) => job.status === "running");
      if (!jobs.length) return;
      const job = jobs[0];
      if (onResume) onResume(job);
      pollJob(job.id, { onUpdate, onDone });
    })
    .catch(() => {});
}
