// Source profile validation + exact origin/path matching (runtime re-check).
export const UNSAFE_VALUES = new Set(["value", "password", "checked", "selected"]);

// Declared origins of the built-in X sensor; runCapture re-checks the active
// tab against this scope exactly like a dom.selectors profile.
export const BUILTIN_X = {
  id: "x.builtin", adapter: "x.builtin", revision: 1, enabled: true,
  origins: ["https://x.com", "https://twitter.com"],
  path_prefixes: [], capture: "manual",
};

export function validateProfile(p) {
  const errors = [];
  if (!p || typeof p !== "object") return ["profile must be an object"];
  if (p.adapter !== "dom.selectors") errors.push("adapter must be dom.selectors");
  if (!Array.isArray(p.origins) || p.origins.length === 0) errors.push("origins required");
  for (const origin of p.origins || []) {
    try {
      const u = new URL(origin);
      if (u.protocol !== "https:" || u.username || u.pathname !== "/") {
        errors.push(`origin must be exact HTTPS origin: ${origin}`);
      }
    } catch { errors.push(`invalid origin: ${origin}`); }
  }
  const sel = p.selectors || {};
  if (!sel.item) errors.push("selectors.item required");
  if (!sel.item_key || !sel.item_key.attribute) errors.push("selectors.item_key.attribute required");
  if (sel.item_key && UNSAFE_VALUES.has(sel.item_key.attribute)) {
    errors.push("item_key attribute is not readable");
  }
  for (const name of ["text", "link"]) {
    const spec = sel[name];
    if (spec && spec.value !== "text" && UNSAFE_VALUES.has(spec.value)) {
      errors.push(`selectors.${name}.value is not readable`);
    }
  }
  return errors;
}

export function pathMatchesPrefix(pathname, prefixes) {
  if (!prefixes || prefixes.length === 0) return true;
  return prefixes.some((prefix) => {
    if (prefix.endsWith("/")) return pathname.startsWith(prefix);
    return pathname === prefix || pathname.startsWith(prefix + "/");
  });
}

export function profileMatchesUrl(profile, rawUrl) {
  let url;
  try { url = new URL(rawUrl); } catch { return false; }
  if (url.protocol !== "https:" || url.username || url.password) return false;
  const origin = `https://${url.host}`;
  if (!profile.origins.includes(origin)) return false;
  return pathMatchesPrefix(url.pathname, profile.path_prefixes || []);
}

export function hostPatternForOrigin(origin) {
  return `${origin}/*`;
}

function validChipItem(item) {
  if (!item || typeof item !== "object") return false;
  if (typeof item.source_id !== "string" || item.source_id.length > 64) return false;
  if (typeof item.item_id !== "string" || !item.item_id || item.item_id.length > 128) return false;
  if (!Number.isInteger(item.revision) || item.revision < 1) return false;
  if (!Number.isInteger(item.source_revision) || item.source_revision < 1) return false;
  if (typeof item.text !== "string" || item.text.length > 20000) return false;
  if (!Array.isArray(item.links) || item.links.length > 20) return false;
  for (const link of item.links) {
    try {
      const u = new URL(link);
      if (u.protocol !== "https:" || u.username || u.password) return false;
    } catch { return false; }
  }
  if (item.relations !== undefined) {
    if (!Array.isArray(item.relations) || item.relations.length > 20) return false;
    for (const rel of item.relations) {
      if (!rel || typeof rel.kind !== "string" || typeof rel.item_id !== "string") return false;
    }
  }
  return true;
}

// Authorization for in-page chip clicks. A content/injected script may only
// supply one bounded observation for the active profile revision on a page
// inside that profile's scope; every other op (dashboard.open, job.submit,
// ...) from a non-popup sender is rejected here by shape.
export function chipCaptureProfile(message, sender, runtimeId, profiles) {
  if (!message || message.type !== "pxx-chip-capture" || message.version !== 1) return null;
  if (!sender || sender.id !== runtimeId || sender.frameId !== 0) return null;
  if (!sender.tab || sender.tab.id == null) return null;
  if (!validChipItem(message.item)) return null;
  const item = message.item;
  const url = sender.tab.url || "";
  const found = (profiles || []).find((p) => p.id === item.source_id
    && p.revision === item.source_revision && profileMatchesUrl(p, url));
  return found || null;
}
