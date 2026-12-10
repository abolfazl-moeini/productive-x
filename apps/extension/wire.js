// Native Messaging wire helpers (handshake-bound origin verification).
export const WIRE_VERSION = 1;

export function buildRequest(op, body, requestId) {
  return { v: WIRE_VERSION, request_id: String(requestId), op, body: body || {} };
}

export function isCanonicalRoute(route) {
  return route === "/" || /^\/jobs\/[A-Za-z0-9\-]{1,64}$/.test(route);
}

// The browser client verifies the returned origin/route against the
// authenticated dashboard endpoint captured during the current handshake.
export function verifyDashboardTarget(origin, route, expectedOrigin) {
  if (!expectedOrigin || origin !== expectedOrigin) return false;
  let parsed;
  try { parsed = new URL(origin); } catch { return false; }
  return parsed.protocol === "http:" && parsed.hostname === "127.0.0.1"
    && isCanonicalRoute(route);
}

export function responseError(response) {
  if (response && response.error) return response.error;
  return null;
}

// Request/response bookkeeping for one Native Messaging port. Kept here
// (pure, tested) so a disconnect can never resolve a waiter with an Error.
export class PendingRequests {
  constructor() { this._waiters = new Map(); }

  get size() { return this._waiters.size; }

  add(requestId) {
    const promise = new Promise((resolve, reject) => {
      this._waiters.set(requestId, { resolve, reject });
    });
    return promise;
  }

  settle(requestId, message) {
    const waiter = this._waiters.get(requestId);
    if (!waiter) return false;
    this._waiters.delete(requestId);
    waiter.resolve(message);
    return true;
  }

  fail(requestId, error) {
    const waiter = this._waiters.get(requestId);
    if (!waiter) return false;
    this._waiters.delete(requestId);
    waiter.reject(error);
    return true;
  }

  failAll(error) {
    const waiters = [...this._waiters.values()];
    this._waiters.clear();
    for (const waiter of waiters) waiter.reject(error);
  }
}
