import { describe, expect, it } from "vitest";
import { createJobCard, renderJobs } from "../../apps/dashboard/app.js";

window.__pxx_dashboard_autostart = false;

describe("F2-dom dashboard inert rendering", () => {
  it("renders job titles as inert text only (no elements from payload)", () => {
    const container = document.createElement("div");
    renderJobs(container, [{
      job_id: "job-1", status: "needs_input", version: 1,
      plan_hash: "a".repeat(64),
      summary: { title: '<img src=x onerror="alert(1)">' },
    }], { onApprove: () => {}, onCancel: () => {} });
    expect(container.querySelector("img")).toBeNull();
    expect(container.textContent).toContain('<img src=x onerror="alert(1)">');
    expect(container.querySelector("button")?.textContent).toBe("Approve");
  });

  it("shows no approve button for completed jobs", () => {
    const card = createJobCard({
      job_id: "job-2", status: "completed", version: 3,
      plan_hash: "b".repeat(64), summary: { title: "done" },
    }, { onApprove: () => {}, onCancel: () => {} });
    expect(card.querySelectorAll("button")).toHaveLength(0);
    expect(card.textContent).toContain("completed");
  });
});
