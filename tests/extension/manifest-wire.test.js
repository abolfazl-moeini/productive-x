import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { buildRequest, verifyDashboardTarget } from "../../apps/extension/wire.js";

describe("F2-dom manifest least privilege", () => {
  it("has no required host permissions, all_urls, or debugger", () => {
    const manifest = JSON.parse(readFileSync("apps/extension/manifest.json", "utf8"));
    expect(manifest.permissions).toEqual(["storage", "nativeMessaging", "alarms"]);
    expect(manifest.optional_permissions).toEqual(["scripting"]);
    expect(manifest.optional_host_permissions).toEqual(["https://*/*"]);
    const blob = JSON.stringify(manifest);
    expect(blob).not.toContain("debugger");
    expect(blob).not.toContain("<all_urls>");
    expect(manifest.content_scripts).toBeUndefined();
  });
});

describe("F5-contract wire dashboard target verification", () => {
  it("accepts only the handshake origin with a canonical route", () => {
    const expected = "http://127.0.0.1:8787";
    expect(verifyDashboardTarget(expected, "/", expected)).toBe(true);
    expect(verifyDashboardTarget(expected, "/jobs/abc-123", expected)).toBe(true);
    expect(verifyDashboardTarget("https://evil.example", "/", expected)).toBe(false);
    expect(verifyDashboardTarget(expected, "https://evil.example/x", expected)).toBe(false);
    expect(verifyDashboardTarget(expected, "//evil.example", expected)).toBe(false);
    expect(verifyDashboardTarget(expected, "/", null)).toBe(false);
  });

  it("builds versioned request envelopes", () => {
    expect(buildRequest("hello", {}, "r1"))
      .toEqual({ v: 1, request_id: "r1", op: "hello", body: {} });
  });
});
