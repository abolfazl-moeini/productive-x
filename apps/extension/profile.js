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
