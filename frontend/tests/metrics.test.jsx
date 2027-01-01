import assert from "node:assert/strict";
import { test } from "node:test";

import { formatDuration, metricsStrip, summarizeMetrics, usageRows } from "../src/metrics.js";

const metrics = { runs_total: 40, patch_attempts_total: 52, avg_run_duration_seconds: 372.4, by_terminal_status: { success_draft_pr_ready: 8, success_fix_proposed: 12, escalated: 6, failed_closed: 4, cancelled: 2 }, feedback: { events_total: 5, by_outcome: { accepted: 3, edited: 1, rejected: 1 } }, publish_modes: { dry_run: 15, live: 5 } };

test("durations read as seconds, minutes or hours, and unknown stays unknown", () => {
  assert.equal(formatDuration(42), "42s");
  assert.equal(formatDuration(372.4), "6m 12s");
  assert.equal(formatDuration(3900), "1h 05m");
  assert.equal(formatDuration(null), null);
  assert.equal(formatDuration(undefined), null);
});

test("figures are the server's counts, not derived trends", () => {
  const summary = summarizeMetrics(metrics);
  assert.deepEqual({ runs: summary.runs, fixes: summary.fixes, needsPerson: summary.needsPerson, patchAttempts: summary.patchAttempts, verdicts: summary.verdicts }, { runs: 40, fixes: 20, needsPerson: 10, patchAttempts: 52, verdicts: 5 });
  assert.equal(summary.duration, "6m 12s");
  assert.equal(summarizeMetrics(null), null);
  assert.equal(summarizeMetrics({}).runs, 0);
});

test("the Overview strip shows runs, outcomes, average time and verdicts, with no trend wording", () => {
  const html = metricsStrip({ metrics });
  for (const text of ["Runs", "40", "Fixes ready", "50% of all runs", "Needed a person", "6 escalated · 4 failed closed", "Average run time", "6m 12s", "3 accepted · 1 edited · 1 rejected"]) assert.ok(html.includes(text), text);
  assert.ok(!/trend|vs |last week|↑|↓|%\s*(up|down)/i.test(html));
});

test("average time describes completion even when finished runs have no timing", () => {
  assert.match(metricsStrip({ metrics }), /Start to finish/);
  assert.match(metricsStrip({ metrics: { ...metrics, avg_run_duration_seconds: null } }), /No timing data/);
});

test("empty and failing metrics say so instead of inventing numbers", () => {
  assert.match(metricsStrip({ loading: true }), /Loading run figures/);
  const failed = metricsStrip({ error: "boom" });
  assert.ok(failed.includes("unavailable") && failed.includes('data-action="reload-metrics"'));
  assert.equal(metricsStrip({}), "");
  const quiet = metricsStrip({ metrics: { runs_total: 0 } });
  assert.ok(quiet.includes("No runs yet") && quiet.includes("None yet") && quiet.includes("No verdicts recorded yet"));
  assert.ok(metricsStrip({ metrics, error: "late" }).includes("Couldn’t refresh"));
});

test("profile usage lists the same figures", () => {
  const html = usageRows(metrics);
  for (const text of ["Runs", "Fixes ready", "Needed a person", "Average run time", "6m 12s", "Verdicts", "Patch attempts", "52"]) assert.ok(html.includes(text), text);
  assert.equal(usageRows(null), "");
});
