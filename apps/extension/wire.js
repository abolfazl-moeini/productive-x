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
