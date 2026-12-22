import assert from "node:assert/strict";
import { test } from "node:test";
import { GROUPS, LIST_ROWS, deliveryFacts, feedMarkup, listsMarkup, shortRepo, storyFeed, groupCounts, groupIcon, groupPills, groupRuns, inIgnis, parseView, reviewNote, shortCount, viewHash } from "../src/overview.js";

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

test("each Overview list stops at four rows, links to its group and escapes run data", () => {
  const many = Array.from({ length: 6 }, (_, i) => run(`<b>${i}`, "escalated"));
  const html = listsMarkup({ runs: many, ago: () => "1h ago" });
  assert.equal(html.split('data-run-group="attention"').length - 1, LIST_ROWS);
  assert.ok(html.includes("See all 6") && html.includes('data-open-view="attention"'));
  assert.ok(html.includes("No fixes waiting for review") && html.includes("Nothing is running"));
  assert.ok(html.includes("&lt;b&gt;0") && !html.includes("<b>0"));
});

test("rows say what a person needs: the fix, the stage or the reason", () => {
  const html = listsMarkup({ runs, records, ago: () => "now" });
  assert.ok(html.includes("Review your fix") && html.includes("Dry run, nothing posted"));
  assert.ok(html.includes("Validating in sandbox") && html.includes("Waiting to start"));
  assert.ok(html.includes("#warning") && html.includes("Failed closed"));
});

test("History tells audit events and status changes, newest first", () => {
  const record = { sandbox_mode: "live", audit_events: [{ at: "2026-08-17T07:49:00Z", node: "reproduce", event: "reproduced" }, { at: "2026-08-17T07:45:00Z", node: "evidence", event: "enter" }] };
  const fixed = run("checkout", "success_draft_pr_ready", "2026-08-17T07:51:00Z");
  const items = storyFeed([fixed], { checkout: record });
  assert.deepEqual(items.map((item) => item.text), ["Draft PR ready for acme/checkout", "Ignis reproduced the failure in a sandbox"]);
  // A replayed recording is never told as Ignis having run it.
  const replay = storyFeed([fixed], { checkout: { ...record, sandbox_mode: "recorded_stub" } });
  assert.equal(replay[1].text, "Recorded reproduction replayed for acme/checkout");
  const html = feedMarkup(items, { runs: [fixed] });
  assert.ok(html.includes('data-open-run="checkout"') && html.includes('data-run-group="review"') && html.includes("ignis-logo-white"));
  assert.ok(feedMarkup([], {}).includes("Nothing has happened yet"));
});

test("very long repository names are shortened in History, keeping both ends", () => {
  assert.equal(shortRepo("northstar/checkout"), "northstar/checkout");
  assert.equal(shortRepo("northwind-industries-holdings/payments-reconciliation-service-v2"), "northwind-in…/payments-re…-service-v2");
});

test("Needs attention pills count each outcome and never show a zero", () => {
  const html = groupPills("attention", groupRuns("attention", [...runs, run("h", "escalated")]));
  assert.ok(html.includes("2 Escalated") && html.includes("1 Failed closed"));
  assert.ok(!groupPills("attention", [run("a", "failed_closed")]).includes("Escalated"));
  assert.equal(groupPills("attention", []), "");
});

test("the sandbox pill waits for every running run's record and wears the Ignis logo", () => {
  const progress = groupRuns("progress", [...runs, run("h", "running")], records);
  assert.doesNotMatch(groupPills("progress", progress, records), /In Ignis sandbox/);
  const html = groupPills("progress", progress, { ...records, h: { status: "running", current_node: "diagnose" } });
  assert.match(html, /ignis-logo-white\.png[^>]*>1 In Ignis sandbox/);
  assert.match(html, /1 Waiting to start/);
});

test("a dry run is never counted or described as a delivered fix, with or without its record", () => {
  const live = { ...run("live", "success_draft_pr_ready"), terminal_reason: "draft_pr_opened" };
  const dry = { ...run("dry", "success_draft_pr_ready"), terminal_reason: "draft_pr_dry_run" };
  assert.equal(reviewNote(dry), "Dry run, nothing posted");
  assert.equal(reviewNote(live), "Draft PR opened live");
  assert.equal(reviewNote(runs[2], records.c), "Dry run, nothing posted");
  assert.equal(reviewNote(run("x", "success_draft_pr_ready")), "Open the run to see how it was delivered");
  const html = groupPills("review", [live, dry]);
  assert.ok(html.includes("1 Draft PR ready") && html.includes("1 Dry run") && !html.includes("Fix proposed"));
});

test("Safety pills show delivery totals only once there are some", () => {
  const html = groupPills("safety", [], {}, deliveryFacts(runs, {}, { live: 3, dry_run: 4 }));
  assert.ok(html.includes("3 Live") && html.includes("4 Dry run"));
  assert.equal(groupPills("safety", [], {}, deliveryFacts(runs, {})), "");
});
