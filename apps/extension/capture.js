// Page-side extraction. These two functions are serialized by
// chrome.scripting.executeScript — they must stay fully self-contained
// (no imports, no closure references).

export function captureDomInPage(profile) {
  const diagnostics = [];
  const unsafe = new Set(["value", "password", "checked", "selected"]);
  const textSpec = profile.selectors.text;
  const linkSpec = profile.selectors.link;
  const keyAttr = profile.selectors.item_key.attribute;
  if (unsafe.has(keyAttr)) diagnostics.push("unsafe item_key attribute");
  for (const spec of [textSpec, linkSpec]) {
    if (spec && spec.value !== "text" && unsafe.has(spec.value)) {
      diagnostics.push(`unsafe selector value: ${spec.value}`);
    }
  }
  if (diagnostics.length) return { items: [], diagnostics };
  const readField = (node, spec, fallback) => {
    if (!spec) return fallback;
    const el = spec.selector ? node.querySelector(spec.selector) : node;
    if (!el) return fallback;
    if (spec.value === "text") return (el.textContent || "").trim();
    return el.getAttribute(spec.value) || fallback;
  };
  const items = [];
  const nodes = document.querySelectorAll(profile.selectors.item);
  nodes.forEach((node) => {
    const keyEl = profile.selectors.item_key.selector
      ? node.querySelector(profile.selectors.item_key.selector) : node;
    const rawKey = keyEl ? keyEl.getAttribute(keyAttr) : null;
    if (!rawKey) {
      // A fabricated positional id would let different items collide on one
      // identity; skip and report instead.
      diagnostics.push(`missing item key attribute: ${keyAttr}`);
      return;
    }
    const link = linkSpec ? readField(node, linkSpec, "") : "";
    const links = [];
    if (link) {
      try {
        const u = new URL(link, document.baseURI);
        if (u.protocol === "https:") links.push(u.href);
      } catch { /* ignore malformed link */ }
    }
    items.push({
      source_id: profile.id, source_revision: profile.revision,
      item_id: rawKey, revision: 1,
      text: readField(node, textSpec, "").slice(0, 20000), links,
      relations: [], attributes: {},
    });
  });
  return { items, diagnostics };
}

export function captureXInPage() {
  const statusId = (href) => {
    const m = /\/status\/(\d+)/.exec(href || "");
    return m ? m[1] : null;
  };
  const ownArticles = [...document.querySelectorAll("article")]
    .filter((a) => !a.parentElement || !a.parentElement.closest("article"));
  const items = [];
  for (const article of ownArticles) {
    let permalink = null;
    let ownId = null;
    article.querySelectorAll("a[href]").forEach((a) => {
      if (ownId) return;
      if (a.closest("article") !== article) return;
      const id = statusId(a.getAttribute("href"));
      if (id) { ownId = id; permalink = new URL(a.href, document.baseURI).href; }
    });
    if (!ownId) continue;
    const relations = [];
    article.querySelectorAll("article a[href]").forEach((a) => {
      const qid = statusId(a.getAttribute("href"));
      if (qid && qid !== ownId
          && !relations.some((r) => r.item_id === qid)) {
        relations.push({ kind: "quoted", item_id: qid });
      }
    });
    const chunks = [];
    const walker = document.createTreeWalker(article, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) {
      const parent = node.parentElement;
      if (!parent || parent.closest("article") !== article) continue;
      if (parent.closest("blockquote")) continue;
      if (node.textContent.trim()) chunks.push(node.textContent.trim());
    }
    items.push({
      source_id: "x.builtin", source_revision: 1, item_id: ownId, revision: 1,
      text: chunks.join(" ").slice(0, 20000),
      links: permalink ? [permalink] : [], relations, attributes: {},
    });
  }
  return { items, diagnostics: [] };
}

// Tracks node -> {id, revision, pendingToken}; stale responses after node
// recycling/navigation are discarded by token mismatch.
export class CaptureSession {
  constructor() { this._map = new WeakMap(); this._seq = 0; }
  begin(node, id, revision) {
    const token = ++this._seq;
    this._map.set(node, { id, revision, token });
    return token;
  }
  isCurrent(node, token, id) {
    const rec = this._map.get(node);
    return Boolean(rec && rec.token === token && rec.id === id);
  }
  clear(node) { this._map.delete(node); }
}

// Inert Shadow-DOM chip: textContent only, never HTML.
export function createChip(doc, onCapture) {
  const host = doc.createElement("div");
  host.id = "pxx-chip-host";
  const shadow = host.attachShadow({ mode: "open" });
  const button = doc.createElement("button");
  button.type = "button";
  button.textContent = "Send to Productive-X";
  button.addEventListener("click", () => onCapture());
  shadow.appendChild(button);
  return host;
}
