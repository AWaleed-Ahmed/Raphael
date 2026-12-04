import assert from "node:assert/strict";
import { test } from "node:test";
import { GROUPS, deliveryFacts, digest, digestMarkup, groupCounts, groupIcon, groupRuns, inIgnis, parseView, shortCount, viewHash } from "../src/overview.js";

const run = (run_id, status, updated_at = "2026-08-17T08:00:00Z") => ({ run_id, status, updated_at, repository: { owner: "acme", name: run_id } });
const runs = [run("a", "failed_closed"), run("b", "escalated", "2026-08-17T09:00:00Z"), run("c", "success_fix_proposed", "2026-08-17T10:00:00Z"), run("d", "success_draft_pr_ready"), run("e", "pending", "2026-08-17T11:00:00Z"), run("f", "running"), run("g", "cancelled")];
const records = { c: { publish: { mode: "dry_run", delivery: "issue_snippet" } }, d: { publish: { mode: "live", delivery: "draft_pr", draft: true } }, f: { status: "running", current_node: "validate" } };

test("the open overview view round-trips through the URL hash", () => {
  for (const hash of ["", "#overview", "#overview/all", "#overview/nope"]) assert.equal(parseView(hash), "overview");
  for (const view of ["overview", "attention", "safety"]) assert.equal(parseView(viewHash(view)), view);
});

test("groups hold their statuses with the most important run first", () => {
  assert.deepEqual(groupRuns("attention", runs).map((r) => r.run_id), ["b", "a"]);
  assert.deepEqual(groupRuns("review", runs, records).map((r) => r.run_id), ["d", "c"]);
  assert.deepEqual(groupRuns("progress", runs, records).map((r) => r.run_id), ["f", "e"]);
  assert.equal(groupRuns("recent", runs).length, runs.length);
  assert.equal(inIgnis(records.f), true);
  assert.equal(inIgnis({ status: "running", current_node: "localize" }), false);
});

test("delivery figures are unavailable without a record, and metrics override records", () => {
  assert.deepEqual(deliveryFacts(runs, {}), { live: null, dry: null, total: null, source: "" });
  assert.deepEqual(deliveryFacts(runs, records), { live: 1, dry: 1, total: 2, source: "3 of 7 run records loaded" });
  assert.deepEqual(deliveryFacts(runs, {}, { dry_run: 4 }), { live: 0, dry: 4, total: 4, source: "All runs" });
});

test("sidebar counts show only real figures", () => {
  assert.deepEqual(groupCounts({ runs: [] }), { attention: "0", progress: "0", review: "0", recent: "0", safety: "0" });
  assert.ok(Object.values(groupCounts({ runs: [], loading: true })).every((count) => count === null));
  // Deliveries stay uncounted until every record, or the metrics payload, covers all runs.
  assert.equal(groupCounts({ runs, records }).safety, null);
  const full = Object.fromEntries(runs.map((r) => [r.run_id, records[r.run_id] || {}]));
  assert.equal(groupCounts({ runs, records: full }).safety, "2");
  assert.equal(groupCounts({ runs, publishModes: { live: 3, dry_run: 4 } }).safety, "7");
  const many = Array.from({ length: 100 }, (_, i) => run(`r${i}`, "escalated"));
  assert.equal(groupCounts({ runs: many, capped: true }).recent, "100+");
});

test("the In progress group wears the Ignis logo", () => {
  assert.ok(groupIcon(GROUPS.find((item) => item.id === "progress")).includes("/brands/ignis-logo-white.png"));
  assert.ok(groupIcon(GROUPS.find((item) => item.id === "review")).includes("#git-pull-request"));
});

test("large sidebar counts are shortened and keep the capped marker", () => {
  assert.deepEqual(["0", "999", "100+", "6000", "1500", "154320", "12000+"].map(shortCount), ["0", "999", "100+", "6K", "1.5K", "154K", "12K+"]);
});

test("the digest names one run per group and says when nothing is waiting", () => {
  const rows = digest({ runs: [...runs, run("h", "escalated", "2026-08-17T07:00:00Z")], records });
  assert.equal(rows.length, GROUPS.length);
  // Attention leads with the longest-waiting escalation, not the newest or the failed run.
  assert.equal(rows[0].run.run_id, "h");
  assert.equal(rows.find((row) => row.id === "progress").ignis, true);
  const empty = digestMarkup(digest({ runs: [] }), { badge: () => "", describe: () => "" });
  assert.ok(empty.includes("Nothing needs you right now") && !empty.includes("data-open-run"));
  const html = digestMarkup(rows, { badge: (status) => status, describe: () => "<b>" });
  assert.equal(html.split("data-open-run").length - 1, 5);
  assert.ok(!html.includes("<b>"));
  assert.equal(digest({ runs: [], loading: true })[0].quiet, "Loading runs…");
});
