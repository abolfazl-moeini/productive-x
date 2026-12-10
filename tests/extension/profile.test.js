import { describe, expect, it } from "vitest";
import { captureDomInPage } from "../../apps/extension/capture.js";
import { parseProfile } from "../../apps/extension/profile-yaml.js";
import { BUILTIN_X, chipCaptureProfile, profileMatchesUrl, validateProfile } from "../../apps/extension/profile.js";

const PROFILE = {
  id: "reader.custom", revision: 3, adapter: "dom.selectors", enabled: true,
  origins: ["https://reader.example.org"], path_prefixes: ["/news/"],
  capture: "manual",
  selectors: {
    item: "article[data-id]",
    item_key: { attribute: "data-id" },
    text: { selector: "h2", value: "text" },
    link: { selector: "h2 a", value: "href" },
  },
};

describe("F2-dom generic dom.selectors extraction", () => {
  it("extracts bounded text/link and stable key on a second (non-X) site", () => {
    document.body.innerHTML =
      '<article data-id="story-7"><h2><a href="https://reader.example.org/news/7">Headline</a></h2><p>body</p></article>';
    const out = captureDomInPage(PROFILE);
    expect(out.diagnostics).toEqual([]);
    expect(out.items).toHaveLength(1);
    expect(out.items[0].item_id).toBe("story-7");
    expect(out.items[0].text).toBe("Headline");
    expect(out.items[0].links).toEqual(["https://reader.example.org/news/7"]);
    expect(out.items[0].source_revision).toBe(3);
  });

  it("skips keyless items with a diagnostic instead of unstable index ids", () => {
    document.body.innerHTML =
      '<article data-id="story-1"><h2>A</h2></article><article><h2>B</h2></article>';
    const wideItem = structuredClone(PROFILE);
    wideItem.selectors.item = "article"; // matches nodes without the key attr
    const out = captureDomInPage(wideItem);
    expect(out.items).toHaveLength(1);
    expect(out.items[0].item_id).toBe("story-1");
    expect(out.diagnostics.length).toBeGreaterThan(0);
  });

  it("scopes the builtin X sensor to its declared origins at runtime", () => {
    expect(profileMatchesUrl(BUILTIN_X, "https://x.com/home")).toBe(true);
    expect(profileMatchesUrl(BUILTIN_X, "https://twitter.com/i")).toBe(true);
    expect(profileMatchesUrl(BUILTIN_X, "https://evil.example.com/article")).toBe(false);
    expect(profileMatchesUrl(BUILTIN_X, "http://x.com/home")).toBe(false);
  });

  it("rejects unsafe selector values with a diagnostic and no items", () => {
    document.body.innerHTML = '<article data-id="x"><h2>T</h2></article>';
    const bad = structuredClone(PROFILE);
    bad.selectors.text = { selector: "input", value: "value" };
    const out = captureDomInPage(bad);
    expect(out.items).toEqual([]);
    expect(out.diagnostics.length).toBeGreaterThan(0);
  });

  it("enforces exact origin and segment-aware path at runtime", () => {
    expect(profileMatchesUrl(PROFILE, "https://reader.example.org/news/a")).toBe(true);
    expect(profileMatchesUrl(PROFILE, "https://reader.example.org/newsie/a")).toBe(false);
    expect(profileMatchesUrl(PROFILE, "https://sub.reader.example.org/news/a")).toBe(false);
    expect(profileMatchesUrl(PROFILE, "http://reader.example.org/news/a")).toBe(false);
    expect(validateProfile(PROFILE)).toEqual([]);
  });

  it("parses the plan YAML example profile without a rebuild", () => {
    const yaml = [
      "schema_version: 1",
      "id: reader.custom",
      "revision: 1",
      "adapter: dom.selectors",
      "enabled: false",
      'origins: ["https://reader.example.org"]',
      'path_prefixes: ["/news/"]',
      "capture: manual",
      "selectors:",
      '  item: "article[data-id]"',
      "  item_key:",
      "    attribute: data-id",
      "  text:",
      '    selector: "h2"',
      "    value: text",
      "  link:",
      '    selector: "h2 a"',
      "    value: href",
    ].join("\n");
    const parsed = parseProfile(yaml);
    expect(parsed.id).toBe("reader.custom");
    expect(parsed.selectors.item_key.attribute).toBe("data-id");
    expect(parsed.origins).toEqual(["https://reader.example.org"]);
    expect(() => parseProfile("a: 1\na: 2\n")).toThrow(/duplicate/);
  });
});

describe("F5-security chip capture sender authorization", () => {
  const RUNTIME_ID = "abcdefghijklmnopabcdefghijklmnop";
  const item = {
    source_id: "reader.custom", source_revision: 3, item_id: "story-7",
    revision: 1, text: "Headline", links: ["https://reader.example.org/news/7"],
  };
  const sender = (over = {}) => ({
    id: RUNTIME_ID, frameId: 0,
    tab: { id: 7, url: "https://reader.example.org/news/story" }, ...over,
  });
  const msg = (over = {}) => ({ type: "pxx-chip-capture", version: 1, item: { ...item, ...over } });

  it("accepts a top-frame in-scope chip message for the active profile revision", () => {
    expect(chipCaptureProfile(msg(), sender(), RUNTIME_ID, [PROFILE])).toBe(PROFILE);
  });

  it("rejects other message types, subframes, foreign senders and non-tab senders", () => {
    expect(chipCaptureProfile({ type: "dashboard.open" }, sender(), RUNTIME_ID, [PROFILE])).toBeNull();
    expect(chipCaptureProfile(msg(), sender({ frameId: 2 }), RUNTIME_ID, [PROFILE])).toBeNull();
    expect(chipCaptureProfile(msg(), sender({ id: "other-extension" }), RUNTIME_ID, [PROFILE])).toBeNull();
    expect(chipCaptureProfile(msg(), { id: RUNTIME_ID, frameId: 0 }, RUNTIME_ID, [PROFILE])).toBeNull();
  });

  it("rejects out-of-scope pages, stale revisions and malformed items", () => {
    const offPage = sender({ tab: { id: 7, url: "https://reader.example.org/blog/x" } });
    expect(chipCaptureProfile(msg(), offPage, RUNTIME_ID, [PROFILE])).toBeNull();
    expect(chipCaptureProfile(msg({ source_revision: 2 }), sender(), RUNTIME_ID, [PROFILE])).toBeNull();
    expect(chipCaptureProfile(msg({ text: "x".repeat(20001) }), sender(), RUNTIME_ID, [PROFILE])).toBeNull();
    expect(chipCaptureProfile(msg({ links: ["http://insecure.example/x"] }), sender(), RUNTIME_ID, [PROFILE])).toBeNull();
    expect(chipCaptureProfile(msg({ source_id: "x.builtin" }), sender(), RUNTIME_ID, [BUILTIN_X])).toBeNull();
  });
});
