// MV3 service worker: native-messaging client, capture orchestration,
// permission reconcile, dashboard handoff. Never executes page code beyond
// packaged capture functions injected in the isolated world.
import { captureDomInPage, captureXInPage, injectChipsInPage } from "./capture.js";
import { BUILTIN_X, chipCaptureProfile, hostPatternForOrigin, profileMatchesUrl } from "./profile.js";
import { PendingRequests, buildRequest, verifyDashboardTarget } from "./wire.js";

const HOST_NAME = "com.productive_x.host";
const state = {
  port: null, hello: null, pending: new PendingRequests(), seq: 0,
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
    state.pending.settle(msg.request_id, msg);
  });
  port.onDisconnect.addListener(() => {
    if (state.port !== port) return;
    state.lastError = chrome.runtime.lastError?.message || state.lastError;
    state.port = null; state.connected = false; state.hello = null;
    state.pending.failAll(new Error("disconnected"));
    setStatus({ connected: false });
    scheduleReconnect();
  });
  request("hello", {}).then((resp) => {
    if (resp && resp.result) {
      state.connected = true; state.backoffMs = 1000;
      state.hello = resp.result;
      state.lastError = null;
      setStatus({ connected: true, hello: resp.result });
    } else {
      resetHandshake(port, resp?.error?.safe_message);
    }
  }).catch((error) => resetHandshake(port, error.message));
}

function resetHandshake(port, message) {
  if (state.port !== port) return;
  state.lastError = message || "daemon handshake failed";
  state.port = null;
  state.hello = null;
  state.connected = false;
  port.disconnect();
  state.pending.failAll(new Error("disconnected"));
  setStatus({ connected: false });
  scheduleReconnect();
}

function request(op, body) {
  if (!state.port) return Promise.reject(new Error("daemon unavailable"));
  const requestId = `ext-${++state.seq}-${Date.now()}`;
  const response = state.pending.add(requestId);
  try {
    state.port.postMessage(buildRequest(op, body, requestId));
  } catch (err) {
    state.pending.fail(requestId, err);
  }
  return response;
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
  const origin = (() => {
    try { return new URL(tab.url).origin; } catch { return null; }
  })();
  if (!origin) throw new Error("active tab has no supported origin");
  const isBuiltinX = sourceId === "x.builtin";
  if (isBuiltinX) {
    // The X sensor must also enforce exact origins at runtime.
    if (!profileMatchesUrl(BUILTIN_X, tab.url || "")) {
      throw new Error("active tab is outside the X sensor scope");
    }
  } else {
    if (!profile) throw new Error("unknown source");
    if (!profileMatchesUrl(profile, tab.url || "")) {
      throw new Error("active tab is outside the granted source scope");
    }
  }
  const granted = await chrome.permissions.contains({
    permissions: ["scripting"], origins: [hostPatternForOrigin(origin)],
  });
  if (!granted) throw new Error("source permission not granted");
  const fn = isBuiltinX ? captureXInPage : captureDomInPage;
  const args = isBuiltinX ? [] : [profile];
  const results = await chrome.scripting.executeScript({
    target: { tabId: tab.id, frameIds: [0] }, func: fn, args, world: "ISOLATED",
  });
  const payload = results && results[0] ? results[0].result : null;
  if (!payload || !Array.isArray(payload.items)) throw new Error("capture failed");
  // Best effort: leave one chip per captured item so the user can later send
  // a single item from the page itself. Clicks come back through the
  // sender-authorized chip handler below; this never auto-submits anything.
  await chrome.scripting.executeScript({
    target: { tabId: tab.id, frameIds: [0] }, func: injectChipsInPage,
    args: [isBuiltinX ? null : profile], world: "ISOLATED",
  }).catch(() => {});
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
  // One stable submission identity per proposal, including after a lost reply.
  const idempotencyKey = `proposal-${proposal.proposal_id}`;
  const resp = await request("job.submit", {
    submit: { proposal_id: proposalId, idempotency_key: idempotencyKey,
              input: proposal.input || {} },
  });
  if (resp.error) throw new Error(resp.error.safe_message || "submit failed");
  return resp.result;
}

async function handleChipCapture(msg, sender) {
  const profiles = [...(await getProfiles()), BUILTIN_X];
  const profile = chipCaptureProfile(msg, sender, chrome.runtime.id, profiles);
  if (!profile) throw new Error("chip capture not authorized for this page");
  let origin = null;
  try { origin = new URL(sender.tab.url).origin; } catch { origin = null; }
  if (!origin) throw new Error("chip capture has no supported origin");
  const granted = await chrome.permissions.contains({
    permissions: ["scripting"], origins: [hostPatternForOrigin(origin)],
  });
  if (!granted) throw new Error("source permission not granted");
  // Forward only the validated, bounded fields; the daemon re-validates the
  // SourceItem (URL guard, revisions, bounds) before deciding.
  const raw = msg.item;
  const item = {
    source_id: raw.source_id, source_revision: raw.source_revision,
    item_id: raw.item_id, revision: raw.revision, text: raw.text,
    links: raw.links || [], relations: raw.relations || [], attributes: {},
    observed_at: new Date().toISOString(),
  };
  const proposals = await decideAndStore([item], []);
  return { proposals: proposals.length, source_id: profile.id };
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

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || sender.id !== chrome.runtime.id) return false;
  if (sender.url !== chrome.runtime.getURL("popup.html")) {
    // Non-popup senders (in-page chips) may only supply one observation for
    // the authorized handler; they can never mint a handoff or submit work.
    if (msg.type !== "pxx-chip-capture" || !sender.tab) return false;
    handleChipCapture(msg, sender)
      .then((v) => sendResponse({ ok: true, value: v }))
      .catch((e) => sendResponse({ ok: false, error: String(e && e.message || e) }));
    return true;
  }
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
