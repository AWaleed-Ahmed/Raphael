import assert from "node:assert/strict";
import { test } from "node:test";
import { deliveryFacts, groupRuns, inIgnis, parseView, summarize, summaryMarkup, viewHash } from "../src/overview.js";

const run = (run_id, status, updated_at = "2026-08-17T08:00:00Z") => ({ run_id, status, updated_at, repository: { owner: "acme", name: run_id } });
const runs = [run("a", "failed_closed"), run("b", "escalated", "2026-08-17T09:00:00Z"), run("c", "success_fix_proposed", "2026-08-17T10:00:00Z"), run("d", "success_draft_pr_ready"), run("e", "pending", "2026-08-17T11:00:00Z"), run("f", "running"), run("g", "cancelled")];
const records = { c: { publish: { mode: "dry_run", delivery: "issue_snippet" } }, d: { publish: { mode: "live", delivery: "draft_pr", draft: true } }, f: { status: "running", current_node: "validate" } };

test("the open overview view round-trips through the URL hash", () => {
  assert.equal(parseView(""), "summary");
  assert.equal(parseView("#overview/nope"), "summary");
  for (const view of ["summary", "all", "attention", "safety"]) assert.equal(parseView(viewHash(view)), view);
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

test("summary cards cover zero, loading and capped data without invented numbers", () => {
  const helpers = { badge: (status) => status, describe: () => "" };
  const empty = summaryMarkup(summarize({ runs: [] }), helpers);
  assert.ok(empty.includes("Nothing needs you right now") && empty.includes("Unavailable"));
  assert.ok(summaryMarkup(summarize({ runs: [], loading: true }), helpers).includes("Loading runs"));
  const many = Array.from({ length: 100 }, (_, i) => run(`r${i}`, "escalated"));
  assert.equal(summarize({ runs: many, capped: true }).find((card) => card.id === "recent").countText, "100+");
  const html = summaryMarkup(summarize({ runs, records }), helpers);
  assert.ok(html.includes("/brands/ignis-logo-white.png") && html.includes("Dry run, nothing posted"));
  assert.ok(!html.includes("99.2") && !html.includes("18%"));
});
