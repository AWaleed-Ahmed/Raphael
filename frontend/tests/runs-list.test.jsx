import assert from "node:assert/strict";
import { test } from "node:test";

import { appendRuns, filtersActive, footerNote, matchesFilters, parseRepoFilter, runsQuery, searchRuns } from "../src/runs-list.js";

const run = (id, owner, name, status = "escalated", failure = "") => ({ run_id: id, status, failure_class: failure, repository: { owner, name } });

test("the repository filter accepts owner/name or a bare name", () => {
  assert.deepEqual(parseRepoFilter(" acme/checkout "), { owner: "acme", repo: "checkout" });
  assert.deepEqual(parseRepoFilter("checkout"), { repo: "checkout" });
  assert.deepEqual(parseRepoFilter("/acme/checkout/"), { owner: "acme", repo: "checkout" });
  assert.deepEqual(parseRepoFilter("  "), {});
});

test("the query carries the server filters, the limit and next_cursor", () => {
  assert.equal(runsQuery(), "/v1/runs?limit=50");
  assert.equal(runsQuery({ repo: "acme/checkout", status: "failed_closed" }, "run-9"), "/v1/runs?limit=50&owner=acme&repo=checkout&status=failed_closed&cursor=run-9");
  assert.equal(runsQuery({ repo: "api" }, null, 100), "/v1/runs?limit=100&repo=api");
});

test("Load more appends a page without repeating a run", () => {
  assert.deepEqual(appendRuns([{ run_id: "a" }, { run_id: "b" }], [{ run_id: "b" }, { run_id: "c" }]).map((r) => r.run_id), ["a", "b", "c"]);
});

test("search matches id, repository, failure class and status", () => {
  const runs = [run("run-1", "acme", "checkout", "escalated", "probe_misconfiguration"), run("run-2", "northstar", "inventory", "running")];
  assert.deepEqual(searchRuns(runs, "probe").map((r) => r.run_id), ["run-1"]);
  assert.deepEqual(searchRuns(runs, "NORTHSTAR/inv").map((r) => r.run_id), ["run-2"]);
  assert.deepEqual(searchRuns(runs, "running").map((r) => r.run_id), ["run-2"]);
  assert.equal(searchRuns(runs, "  ").length, 2);
});

test("demo filtering matches the server's semantics", () => {
  const runs = [run("1", "acme", "checkout", "escalated"), run("2", "acme", "api", "running"), run("3", "other", "checkout", "running")];
  assert.deepEqual(runs.filter((r) => matchesFilters(r, { repo: "checkout" })).map((r) => r.run_id), ["1", "3"]);
  assert.deepEqual(runs.filter((r) => matchesFilters(r, { repo: "acme/checkout" })).map((r) => r.run_id), ["1"]);
  assert.deepEqual(runs.filter((r) => matchesFilters(r, { status: "running" })).map((r) => r.run_id), ["2", "3"]);
  assert.equal(filtersActive({ repo: " ", status: "" }), false);
  assert.equal(filtersActive({ repo: "x" }), true);
  assert.equal(filtersActive({ status: "running" }), true);
});

test("the footer states what is shown and only counts what the server counted", () => {
  assert.equal(footerNote({ shown: 50, total: 240 }), "Showing 50 of 240 runs");
  assert.equal(footerNote({ shown: 50, total: 240, filtered: true, hasMore: true }), "Showing 50 runs, more available");
  assert.equal(footerNote({ shown: 1 }), "Showing 1 run");
  assert.match(footerNote({ shown: 3, searching: true, hasMore: true }), /3 matches among the runs loaded so far/);
});

test("search is a server filter: q joins the query and counts as an active filter", () => {
  assert.equal(runsQuery({ q: "  pull/9 " }), "/v1/runs?limit=50&q=pull%2F9");
  assert.equal(runsQuery({ repo: "acme/api", q: "" }), "/v1/runs?limit=50&owner=acme&repo=api");
  assert.equal(filtersActive({ repo: "", status: "", q: "oom" }), true);
  assert.equal(filtersActive({ repo: "", status: "", q: "  " }), false);
  assert.equal(matchesFilters({ run_id: "run-1", repository: { owner: "a", name: "b" }, status: "running" }, { q: "run-1" }), true);
  assert.equal(matchesFilters({ run_id: "run-1", repository: { owner: "a", name: "b" }, status: "running" }, { q: "zzz" }), false);
});
