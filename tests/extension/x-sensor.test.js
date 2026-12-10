import { describe, expect, it } from "vitest";
import { CaptureSession, captureXInPage, createChip } from "../../apps/extension/capture.js";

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
