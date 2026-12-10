import { describe, expect, it } from "vitest";
import { CaptureSession, captureXInPage, createChip, injectChipsInPage } from "../../apps/extension/capture.js";

describe("F2-dom X sensor identity", () => {
  it("derives stable ID from own permalink and separates nested quote", () => {
    document.body.innerHTML = `
      <article>
        <div><a href="https://x.com/someone/status/111">time</a></div>
        <p>my own words</p>
        <blockquote><article>
          <a href="https://x.com/other/status/222">quoted time</a>
          <p>quoted text must not leak</p>
        </article></blockquote>
      </article>`;
    const out = captureXInPage();
    expect(out.items).toHaveLength(1);
    expect(out.items[0].item_id).toBe("111");
    expect(out.items[0].text).toContain("my own words");
    expect(out.items[0].text).not.toContain("quoted text");
    expect(out.items[0].relations).toEqual([{ kind: "quoted", item_id: "222" }]);
  });

  it("discards stale responses after node recycling via WeakMap token", () => {
    document.body.innerHTML = '<article><p>x</p></article>';
    const node = document.querySelector("article");
    const session = new CaptureSession();
    const staleToken = session.begin(node, "111", 1);
    const freshToken = session.begin(node, "999", 1); // node recycled, new id
    expect(session.isCurrent(node, staleToken, "111")).toBe(false);
    expect(session.isCurrent(node, freshToken, "999")).toBe(true);
    session.clear(node);
    expect(session.isCurrent(node, freshToken, "999")).toBe(false);
  });

  it("renders chip button as inert text in shadow DOM", () => {
    let clicks = 0;
    const host = createChip(document, () => { clicks += 1; });
    document.body.appendChild(host);
    const button = host.shadowRoot.querySelector("button");
    expect(button.textContent).toBe("Send to Productive-X");
    button.click();
    expect(clicks).toBe(1);
    expect(host.shadowRoot.querySelector("img")).toBeNull();
  });
});

describe("F5-dom in-page chip wiring", () => {
  function stubChrome() {
    const sent = [];
    globalThis.chrome = { runtime: { sendMessage: async (m) => { sent.push(m); } } };
    return sent;
  }

  it("injects one chip per own article and sends only the clicked item", () => {
    const sent = stubChrome();
    document.body.innerHTML = `
      <article><a href="https://x.com/a/status/111">t</a><p>first post</p></article>
      <article><a href="https://x.com/b/status/222">t</a><p>second post</p>
        <blockquote><article><a href="https://x.com/c/status/333">q</a>
        <p>quoted secret</p></article></blockquote></article>`;
    expect(injectChipsInPage(null)).toBe(2);
    expect(document.querySelectorAll(".pxx-chip-host")).toHaveLength(2);
    const second = document.querySelectorAll(".pxx-chip-host")[1];
    second.shadowRoot.querySelector("button").click();
    expect(sent).toHaveLength(1);
    expect(sent[0].type).toBe("pxx-chip-capture");
    expect(sent[0].item.item_id).toBe("222");
    expect(sent[0].item.text).toContain("second post");
    expect(sent[0].item.text).not.toContain("quoted secret");
    // Idempotent: a second injection adds no duplicates.
    expect(injectChipsInPage(null)).toBe(0);
    expect(document.querySelectorAll(".pxx-chip-host")).toHaveLength(2);
  });

  it("does not send after the article was removed from the page", () => {
    const sent = stubChrome();
    document.body.innerHTML =
      '<article><a href="https://x.com/a/status/111">t</a><p>gone soon</p></article>';
    expect(injectChipsInPage(null)).toBe(1);
    const host = document.querySelector(".pxx-chip-host");
    document.querySelector("article").remove();
    host.shadowRoot.querySelector("button").click();
    expect(sent).toHaveLength(0);
  });

  it("injects profile chips for a dom.selectors site and sends the clicked item", () => {
    const sent = stubChrome();
    document.body.innerHTML =
      '<article data-id="item-9"><h2>Headline</h2><a href="https://example.org/a">read</a></article>';
    const profile = {
      id: "reader.custom", revision: 3,
      selectors: {
        item: "article[data-id]", item_key: { attribute: "data-id" },
        text: { selector: "h2", value: "text" },
        link: { selector: "h2 a", value: "href" },
      },
    };
    expect(injectChipsInPage(profile)).toBe(1);
    document.querySelector(".pxx-chip-host").shadowRoot.querySelector("button").click();
    expect(sent).toHaveLength(1);
    expect(sent[0].item).toMatchObject({
      source_id: "reader.custom", source_revision: 3, item_id: "item-9", text: "Headline",
    });
  });
});
