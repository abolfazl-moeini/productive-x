// Local dashboard UI. All rendering uses textContent (inert text only).
export function createJobCard(job, handlers) {
  const card = document.createElement("section");
  card.className = "job";
  const title = document.createElement("h2");
  title.textContent = job.summary && job.summary.title
    ? String(job.summary.title) : job.job_id;
  const meta = document.createElement("p");
  meta.textContent = `${job.job_id} · v${job.version} · plan ${String(job.plan_hash).slice(0, 12)}…`;
  const badge = document.createElement("span");
  badge.className = "badge";
  badge.textContent = job.status;
  card.append(title, meta, badge);
  const canAct = ["needs_input", "queued", "running"].includes(job.status);
  if (canAct && handlers) {
    if (job.status === "needs_input") {
      const approve = document.createElement("button");
      approve.type = "button";
      approve.textContent = "Approve";
      approve.addEventListener("click", () => handlers.onApprove(job.job_id, job.plan_hash));
      card.appendChild(approve);
    }
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.textContent = "Cancel";
    cancel.addEventListener("click", () => handlers.onCancel(job.job_id));
    card.appendChild(cancel);
  }
  return card;
}

export function renderJobs(container, jobs, handlers) {
  container.replaceChildren();
  if (!jobs.length) {
    const empty = document.createElement("p");
    empty.textContent = "No jobs yet.";
    container.appendChild(empty);
    return;
  }
  for (const job of jobs) container.appendChild(createJobCard(job, handlers));
}

function csrfToken() {
  return sessionStorage.getItem("pxx_csrf") || "";
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.error || `request failed (${response.status})`);
  return payload;
}

async function bootstrap() {
  const match = /#handoff=([^&]+)/.exec(location.hash || "");
  if (match) {
    const handoff = decodeURIComponent(match[1]);
    history.replaceState(null, "", location.pathname + location.search);
    const payload = await api("/api/bootstrap", {
      method: "POST", body: JSON.stringify({ handoff }),
    });
    if (payload.csrf_token) sessionStorage.setItem("pxx_csrf", payload.csrf_token);
  }
}

async function mutate(jobId, action, body = {}) {
  await api(`/api/jobs/${encodeURIComponent(jobId)}/${action}`, {
    method: "POST",
    headers: { "X-CSRF-Token": csrfToken() },
    body: JSON.stringify(body),
  });
  await refresh();
}

async function refresh() {
  const match = /^\/jobs\/([a-zA-Z0-9-]+)$/.exec(location.pathname);
  const jobs = match ? [await api(`/api/jobs/${match[1]}`)]
    : (await api("/api/jobs")).jobs || [];
  renderJobs(document.getElementById("app"), jobs, {
    onApprove: (id, hash) => mutate(id, "approve", { plan_hash: hash }).catch(showError),
    onCancel: (id) => mutate(id, "cancel").catch(showError),
  });
}

function showError(err) {
  const node = document.createElement("p");
  node.className = "err";
  node.textContent = String(err.message || err);
  document.getElementById("app").replaceChildren(node);
}

function connectEvents() {
  const source = new EventSource("/api/events?after=0");
  source.onopen = () => { document.getElementById("conn").textContent = "live"; };
  source.onerror = () => { document.getElementById("conn").textContent = "reconnecting…"; };
  source.onmessage = (event) => {
    try {
      const payload = JSON.parse(event.data);
      if (payload.error === "resync_required") { refresh().catch(showError); return; }
      refresh().catch(() => {});
    } catch { /* malformed event ignored */ }
  };
}

export async function start() {
  try {
    await bootstrap();
    await refresh();
    connectEvents();
  } catch (err) {
    showError(err);
  }
}

if (typeof window !== "undefined" && window.__pxx_dashboard_autostart !== false
    && document.getElementById("app")) {
  start();
}
