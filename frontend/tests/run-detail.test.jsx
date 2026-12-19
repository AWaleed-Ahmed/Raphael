import assert from "node:assert/strict";
import { test } from "node:test";
import { createDetailCache, detailKey } from "../src/run-detail.js";

test("run detail cache fetches once per run version and dedupes in-flight loads", async () => {
  const calls = [];
  const cache = createDetailCache(async (runId) => { calls.push(runId); return { run_id: runId, evidence: [] }; });
  const key = detailKey("run-a", "2026-08-17T08:00:00Z");
  assert.equal(cache.status(key), "idle");
  const first = cache.load("run-a", "2026-08-17T08:00:00Z");
  assert.equal(cache.status(key), "loading");
  const second = cache.load("run-a", "2026-08-17T08:00:00Z");
  assert.equal(await first, await second);
  assert.equal(cache.status(key), "ready");
  assert.equal(cache.get(key).run_id, "run-a");
  await cache.load("run-a", "2026-08-17T08:00:00Z");
  assert.deepEqual(calls, ["run-a"]);

  // A newer updated_at on the list row means the cached record is stale.
  await cache.load("run-a", "2026-08-17T08:05:00Z");
  assert.deepEqual(calls, ["run-a", "run-a"]);
});

test("run detail cache records failures and retries on the next load", async () => {
  let fail = true;
  const cache = createDetailCache(async (runId) => { if (fail) throw new Error("run not found"); return { run_id: runId }; });
  assert.equal(await cache.load("run-b"), null);
  assert.equal(cache.status("run-b"), "error");
  assert.equal(cache.error("run-b").message, "run not found");
  fail = false;
  assert.equal((await cache.load("run-b")).run_id, "run-b");
  assert.equal(cache.status("run-b"), "ready");
  assert.equal(cache.error("run-b"), undefined);
});

test("run detail sections render contract fields and skip empty ones", async () => {
  const { renderRunSections, diffView } = await import("../src/run-detail-sections.js");
  const record = JSON.parse((await import("node:fs")).readFileSync(new URL("../../docs/evidence/model-graph-65/compiled-run.json", import.meta.url), "utf8"));
  const html = renderRunSections(record);
  for (const text of ["Pipeline progress", "Evidence collected", "Diagnosis", "threshold 70%", "Localization", "Sandbox reproduction", "Recorded stub", "Patch proposals", "Policy decisions", "Sandbox validation", "Dry run: nothing was published", "Budget &amp; cost", "Audit timeline"]) {
    assert.ok(html.includes(text), `missing ${text}`);
  }
  // Empty errors and no escalation report: no empty shells.
  assert.ok(!html.includes("Escalation report"));
  assert.ok(!html.includes(">Errors<"));

  const live = renderRunSections({ status: "escalated", publish: { mode: "live", ok: true, delivery: "draft_pr", draft: true, pull_request_url: "https://github.com/o/r/pull/7", pull_request_number: 7 }, escalation_report: { reason_code: "low_confidence", recommended_next_checks: ["<b>check</b>"] } });
  assert.ok(live.includes("Review your fix · #7"));
  assert.ok(!live.includes("Dry run"));
  assert.ok(live.indexOf("Escalation report") < live.indexOf("Delivery"));
  assert.ok(live.includes("&lt;b&gt;check&lt;/b&gt;"));

  const diff = diffView("@@ -1 +1 @@\n-old\n+new");
  assert.ok(diff.includes('<span class="del">-old</span>') && diff.includes('<span class="add">+new</span>') && diff.includes('class="hunk"'));
  const feedback = renderRunSections({ status: "success_draft_pr_ready", feedback_history: [{ outcome: "edited", notes: "moved the <port>", actor: "operator:gh-1", recorded_at: "2026-11-18T10:00:00Z" }, { outcome: "accepted", recorded_at: "2026-11-18T11:00:00Z" }] });
  assert.ok(feedback.includes("Feedback") && feedback.includes("2 responses") && feedback.includes("Edited") && feedback.includes("Accepted"));
  assert.ok(feedback.includes("moved the &lt;port&gt;") && !feedback.includes("<port>"));
  assert.ok(!renderRunSections({ status: "success_draft_pr_ready" }).includes("Feedback"));
  assert.equal(renderRunSections({ status: "cancelled" }), "");
  assert.ok(renderRunSections({ status: "pending" }).includes("Validation in progress"));
});

test("run detail cache clear drops records and ignores fetches still in flight", async () => {
  const waiting = new Map();
  const cache = createDetailCache((runId) => (runId === "run-late" ? new Promise((resolve) => waiting.set(runId, resolve)) : { run_id: runId }));
  await cache.load("run-ready");
  assert.equal(cache.status("run-ready"), "ready");
  const inFlight = cache.load("run-late");
  await new Promise((resolve) => setTimeout(resolve));
  cache.clear();
  assert.equal(cache.status("run-ready"), "idle");
  assert.equal(cache.status("run-late"), "idle");
  waiting.get("run-late")({ run_id: "run-late" });
  assert.equal(await inFlight, null);
  assert.equal(cache.status("run-late"), "idle");
  assert.equal(cache.get("run-late"), undefined);
});
