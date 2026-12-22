import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { JSDOM } from "jsdom";
import { runsNews, setTabBadge } from "../src/tab-badge.js";

const run = (run_id, status, created_at = "2026-12-20T10:00:00Z") => ({ run_id, status, created_at });

test("a run that starts or ends is news", () => {
  assert.equal(runsNews([], [run("a", "pending")]), true);
  assert.equal(runsNews([run("a", "running")], [run("b", "pending", "2026-12-20T11:00:00Z"), run("a", "running")]), true);
  for (const ended of ["success_draft_pr_ready", "success_fix_proposed", "escalated", "failed_closed", "cancelled"]) {
    assert.equal(runsNews([run("a", "running")], [run("a", ended)]), true, ended);
  }
});

test("no change, a step inside a run, and an old run paging in are not news", () => {
  assert.equal(runsNews([], []), false);
  assert.equal(runsNews([run("a", "escalated")], [run("a", "escalated")]), false);
  assert.equal(runsNews([run("a", "pending")], [run("a", "running")]), false);
  assert.equal(runsNews([run("a", "escalated")], [run("a", "escalated"), run("old", "escalated", "2026-11-01T10:00:00Z")]), false);
});

test("the dot swaps the console's own icon and comes off again", () => {
  const { document } = new JSDOM(readFileSync(new URL("../console/index.html", import.meta.url), "utf8")).window;
  const href = () => document.querySelector('link[rel="icon"]').getAttribute("href");
  const plain = href();
  setTabBadge(true, document);
  assert.match(href(), /favicon-badge\.svg/);
  setTabBadge(false, document);
  assert.equal(href(), plain);
});

test("the console no longer pops up success messages", () => {
  const main = readFileSync(new URL("../src/main.js", import.meta.url), "utf8");
  const popups = main.split("\n").filter((line) => line.includes('state.toast = { kind: "success"'));
  assert.equal(popups.length, 1, "only the workspace deletion notice before sign-out");
});
