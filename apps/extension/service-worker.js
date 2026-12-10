// MV3 service worker: native-messaging client, capture orchestration,
// permission reconcile, dashboard handoff. Never executes page code beyond
// packaged capture functions injected in the isolated world.
import { captureDomInPage, captureXInPage } from "./capture.js";
import { hostPatternForOrigin, profileMatchesUrl } from "./profile.js";
import { buildRequest, verifyDashboardTarget } from "./wire.js";

const HOST_NAME = "com.productive_x.host";
const state = {
  port: null, hello: null, pending: new Map(), seq: 0,
  backoffMs: 1000, connected: false, lastError: null,
};

function setStatus(patch) {
  chrome.storage.session.set({ pxx_status: { ...state, port: undefined,
    pending: undefined, ...patch } });
}

function scheduleReconnect() {
  const delay = Math.min(30000, state.backoffMs)
    + Math.random() * state.backoffMs * 0.25;
  state.backoffMs = Math.min(30000, state.backoffMs * 2);
  setTimeout(connect, delay);
}

function connect() {
  if (state.port) return;
  let port;
  try {
    port = chrome.runtime.connectNative(HOST_NAME);
  } catch (err) {
    state.lastError = String(err);
    scheduleReconnect();
    return;
  }
  state.port = port;
  port.onMessage.addListener((msg) => {
    const waiter = state.pending.get(msg.request_id);
    if (waiter) { state.pending.delete(msg.request_id); waiter(msg); }
  });
  port.onDisconnect.addListener(() => {
    state.port = null; state.connected = false; state.hello = null;
    for (const [, reject] of state.pending) reject(new Error("disconnected"));
    state.pending.clear();
    setStatus({ connected: false });
    scheduleReconnect();
  });
  request("hello", {}, true).then((resp) => {
    if (resp && resp.result) {
      state.connected = true; state.backoffMs = 1000;
      state.hello = resp.result;
      setStatus({ connected: true, hello: resp.result });
    }
  }).catch(() => scheduleReconnect());
}

function request(op, body, internal = false) {
  void internal;
  return new Promise((resolve, reject) => {
    if (!state.port) { reject(new Error("daemon unavailable")); return; }
    const requestId = `ext-${++state.seq}-${Date.now()}`;
    state.pending.set(requestId, resolve, reject);
    // pending stores resolve only; wrap reject via disconnect handler map
    state.pending.set(requestId, (msg) => resolve(msg));
    try {
      state.port.postMessage(buildRequest(op, body, requestId));
    } catch (err) { state.pending.delete(requestId); reject(err); }
  });
}

async function getProfiles() {
  const stored = await chrome.storage.local.get("pxx_profiles");
  const profiles = stored.pxx_profiles || [];
  return profiles.filter((p) => p.enabled !== false);
}

async function reconcile() {
  const profiles = await getProfiles();
  let scripts = [];
  try { scripts = await chrome.scripting.getRegisteredScripts(); } catch { scripts = []; }
  const wanted = new Set(profiles.map((p) => `pxx-${p.id}-${p.revision}`));
  for (const script of scripts) {
    if (script.id && script.id.startsWith("pxx-") && !wanted.has(script.id)) {
      await chrome.scripting.unregisterRegisteredScripts({ ids: [script.id] })
        .catch(() => {});
    }
  }
  for (const profile of profiles) {
    const granted = await Promise.all(profile.origins.map((origin) =>
      chrome.permissions.contains({ origins: [hostPatternForOrigin(origin)] })));
    if (granted.some(Boolean)) continue;
    const stale = scripts.filter((s) => s.id === `pxx-${profile.id}-${profile.revision}`);
    for (const script of stale) {
      await chrome.scripting.unregisterRegisteredScripts({ ids: [script.id] })
        .catch(() => {});
    }
  }
}

async function activeTabUrl() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab || null;
}

async function runCapture(sourceId) {
  const tab = await activeTabUrl();
  if (!tab || !tab.id) throw new Error("no active tab");
  const profiles = await getProfiles();
  const profile = profiles.find((p) => p.id === sourceId);
  const isBuiltinX = sourceId === "x.builtin";
  if (!isBuiltinX) {
    if (!profile) throw new Error("unknown source");
    if (!profileMatchesUrl(profile, tab.url || "")) {
      throw new Error("active tab is outside the granted source scope");
    }
    const granted = await Promise.all(profile.origins.map((o) =>
      chrome.permissions.contains({ origins: [hostPatternForOrigin(o)] })));
    if (!granted.some(Boolean)) throw new Error("source permission not granted");
  }
  const fn = isBuiltinX ? captureXInPage : captureDomInPage;
  const args = isBuiltinX ? [] : [profile];
  const results = await chrome.scripting.executeScript({
    target: { tabId: tab.id, frameIds: [0] }, func: fn, args, world: "ISOLATED",
  });
  const payload = results && results[0] ? results[0].result : null;
  if (!payload || !Array.isArray(payload.items)) throw new Error("capture failed");
  return payload.items.map((item) => ({
    ...item, observed_at: new Date().toISOString(),
  }));
}

async function decideAndStore(items, candidates) {
  const resp = await request("decision.batch", {
    request: {
      request_id: crypto.randomUUID(), items,
      candidates: candidates || [],
    },
  });
  if (resp.error) throw new Error(resp.error.safe_message || "decision failed");
  const proposals = (resp.result && resp.result.proposals) || [];
  await chrome.storage.session.set({ pxx_proposals: proposals });
  return proposals;
}

async function submitProposal(proposalId) {
  const proposals = (await chrome.storage.session.get("pxx_proposals")).pxx_proposals || [];
  const proposal = proposals.find((p) => p.proposal_id === proposalId);
  if (!proposal) throw new Error("proposal not found");
  const keyField = `pxx_idem_${proposalId}`;
  const stored = await chrome.storage.session.get(keyField);
  // Retained until ack so a retry reuses the same idempotency key; never
  // resubmitted automatically on reconnect.
  const idempotencyKey = stored[keyField] || crypto.randomUUID();
  await chrome.storage.session.set({ [keyField]: idempotencyKey });
  const resp = await request("job.submit", {
    submit: { proposal_id: proposalId, idempotency_key: idempotencyKey,
              input: proposal.input || {} },
  });
  if (resp.error) throw new Error(resp.error.safe_message || "submit failed");
  await chrome.storage.session.remove(keyField);
  return resp.result;
}

async function openDashboard(jobId) {
  const resp = await request("dashboard.open", jobId ? { job_id: jobId } : {});
  if (resp.error) throw new Error(resp.error.safe_message || "dashboard unavailable");
  const { origin, route, handoff } = resp.result || {};
  const expected = state.hello && state.hello.dashboard_origin;
  if (!verifyDashboardTarget(origin, route, expected)) {
    throw new Error("dashboard target failed verification");
  }
  const url = `${origin}${route}#handoff=${encodeURIComponent(handoff)}`;
  await chrome.tabs.create({ url });
  // handoff copy dropped here; only the new tab briefly holds it in fragment
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  void _sender;
  const respond = (promise) => {
    promise.then((v) => sendResponse({ ok: true, value: v }))
      .catch((e) => sendResponse({ ok: false, error: String(e && e.message || e) }));
    return true;
  };
  if (msg.type === "get-state") {
    // MV3 may have suspended the worker (timers lost); a popup query is a
    // reliable wake-up — reconnect instead of relying on setTimeout alone.
    if (!state.port) connect();
    return respond(Promise.resolve({
      connected: state.connected, hello: state.hello,
      proposals: null,
    }).then(async (base) => ({
      ...base,
      proposals: (await chrome.storage.session.get("pxx_proposals")).pxx_proposals || [],
    })));
  }
  if (msg.type === "permissions-changed") return respond(reconcile());
  if (msg.type === "reconnect") { state.backoffMs = 1000; connect(); return respond(Promise.resolve(true)); }
  // Content-script (page) messages may request capture only — never dashboard.
  if (msg.type === "chip-capture") {
    return respond((async () => {
      const items = await runCapture(msg.sourceId || "x.builtin");
      return decideAndStore(items, msg.candidates || []);
    })());
  }
  // Trusted popup messages below require an explicit user-gesture flag set
  // by popup click handlers.
  if (msg.userGesture !== true) {
    sendResponse({ ok: false, error: "user gesture required" });
    return false;
  }
  if (msg.type === "capture") {
    return respond(runCapture(msg.sourceId).then((items) =>
      decideAndStore(items, msg.candidates || [])));
  }
  if (msg.type === "submit-proposal") return respond(submitProposal(msg.proposalId));
  if (msg.type === "open-dashboard") return respond(openDashboard(msg.jobId));
  if (msg.type === "job-status") {
    return respond(request("job.status", { job_id: msg.jobId }));
  }
  return false;
});

chrome.alarms.create("pxx-reconnect", { periodInMinutes: 1 });
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "pxx-reconnect" && !state.port) connect();
});
chrome.runtime.onInstalled.addListener(() => { reconcile().catch(() => {}); });
chrome.runtime.onStartup.addListener(() => { reconcile().catch(() => {}); connect(); });

connect();
reconcile().catch(() => {});
