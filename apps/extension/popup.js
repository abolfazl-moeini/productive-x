// Trusted extension popup UI (user gestures originate here).
import { hostPatternForOrigin, validateProfile } from "./profile.js";
import { parseProfile } from "./profile-yaml.js";

const $ = (id) => document.getElementById(id);
const BUILTIN_X = {
  id: "x.builtin", adapter: "x.builtin", revision: 1, enabled: true,
  origins: ["https://x.com", "https://twitter.com"],
  path_prefixes: [], capture: "manual",
};

function el(tag, text) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
}

function setMessage(text, isError = false) {
  const node = $("message");
  node.textContent = text;
  node.className = isError ? "err" : "ok";
}

async function getProfiles() {
  const stored = await chrome.storage.local.get("pxx_profiles");
  const custom = stored.pxx_profiles || [];
  return [BUILTIN_X, ...custom];
}

async function selectedProfile() {
  const profiles = await getProfiles();
  return profiles.find((p) => p.id === $("source-picker").value) || profiles[0];
}

function send(type, extra = {}) {
  return new Promise((resolve) => {
    chrome.runtime.sendMessage({ type, userGesture: true, ...extra },
      (resp) => resolve(resp || { ok: false, error: "no response" }));
  });
}

async function refreshState() {
  const resp = await send("get-state");
  const status = resp.value || {};
  $("status").textContent = status.connected
    ? "daemon connected" : "daemon offline — browsing continues; reconnect is automatic";
  renderProposals(status.proposals || []);
}

function renderProposals(proposals) {
  const list = $("proposals");
  list.replaceChildren();
  for (const proposal of proposals) {
    const item = el("li");
    item.appendChild(el("span",
      `${proposal.playbook_id}.${proposal.action_id} — ${proposal.item_id}`));
    const submitBtn = el("button", "Create job");
    submitBtn.addEventListener("click", async () => {
      const resp = await send("submit-proposal", { proposalId: proposal.proposal_id });
      if (!resp.ok) { setMessage(resp.error || "submit failed", true); return; }
      setMessage(`job created: ${resp.value.job_id}`);
      await refreshState();
    });
    item.appendChild(submitBtn);
    const openBtn = el("button", "Open");
    openBtn.addEventListener("click", async () => {
      const resp = await send("open-dashboard", {});
      setMessage(resp.ok ? "dashboard opened" : (resp.error || "dashboard unavailable"),
        !resp.ok);
    });
    item.appendChild(openBtn);
    list.appendChild(item);
  }
  if (!proposals.length) list.appendChild(el("li", "No proposals yet."));
}

async function fillPicker() {
  const picker = $("source-picker");
  picker.replaceChildren();
  for (const profile of await getProfiles()) {
    const option = el("option", profile.id);
    option.value = profile.id;
    picker.appendChild(option);
  }
}

async function init() {
  await fillPicker();
  await refreshState();
  $("grant-btn").addEventListener("click", async () => {
    const profile = await selectedProfile();
    const origins = (profile.origins || []).map(hostPatternForOrigin);
    const granted = await chrome.permissions.request({
      permissions: ["scripting"], origins,
    }).catch(() => false);
    setMessage(granted ? "site access granted" : "site access not granted", !granted);
    if (granted) await send("permissions-changed");
  });
  $("revoke-btn").addEventListener("click", async () => {
    const profile = await selectedProfile();
    const origins = (profile.origins || []).map(hostPatternForOrigin);
    await chrome.permissions.remove({ origins }).catch(() => {});
    setMessage("site access revoked");
    await send("permissions-changed");
  });
  $("capture-btn").addEventListener("click", async () => {
    const profile = await selectedProfile();
    const resp = await send("capture", { sourceId: profile.id });
    if (!resp.ok) { setMessage(resp.error || "capture failed", true); return; }
    setMessage(`captured ${(resp.value || []).length} proposal(s)`);
    await refreshState();
  });
  $("dashboard-btn").addEventListener("click", async () => {
    const resp = await send("open-dashboard", {});
    setMessage(resp.ok ? "dashboard opened"
      : `${resp.error || "dashboard unavailable"} — enable with pxx dashboard enable, then pxx serve`,
      !resp.ok);
  });
  $("import-btn").addEventListener("click", async () => {
    try {
      const profile = parseProfile($("profile-text").value);
      profile.enabled = true; // explicit import click enables; host grant still required
      const errors = validateProfile(profile);
      if (errors.length) throw new Error(errors.join("; "));
      const stored = await chrome.storage.local.get("pxx_profiles");
      const profiles = (stored.pxx_profiles || [])
        .filter((p) => p.id !== profile.id);
      profiles.push(profile);
      await chrome.storage.local.set({ pxx_profiles: profiles });
      await fillPicker();
      setMessage(`profile ${profile.id} imported. Grant site access before capture.`);
    } catch (err) {
      setMessage(String(err.message || err), true);
    }
  });
}

init().catch((err) => setMessage(String(err), true));
