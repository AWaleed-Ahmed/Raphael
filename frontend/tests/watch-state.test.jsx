import assert from "node:assert/strict";
import { test } from "node:test";
import { deriveSetup } from "../src/onboarding.js";
import { createIntegrations } from "../src/integrations.js";
import { listsMarkup, nothingNeedsYou } from "../src/overview.js";
import { RECENT_CHECK_IN_MS, deriveWatch, watchMarkup } from "../src/watch-state.js";

const NOW = Date.parse("2026-12-22T12:00:00Z");
const MINUTE = 60_000;
const at = (msAgo) => new Date(NOW - msAgo).toISOString();
const conn = (seenAgo, over = {}) => ({ connector_id: "conn_1", label: "x", created_at: at(9e8), last_used_at: seenAgo === null ? null : at(seenAgo), revoked_at: null, ...over });
const me = { github_login: "octo", tenants: [{ tenant_id: "t1", role: "operator", github_login: "octo", account_type: "User" }] };
const repos = (count) => ({ status: "ready", items: Array.from({ length: count }, (_, index) => ({ full_name: `octo/r${index}` })) });
const ago = (value) => `${Math.round((NOW - Date.parse(value)) / MINUTE)}m ago`;

function watch(items, { status = "ready", repositories = repos(12), checkedAt = NOW, now = NOW, who = me } = {}) {
  const connectors = { status, items, checkedAt };
  return deriveWatch({ model: deriveSetup({ me: who, tenantId: "t1", connectors, repositories }), connectors, now });
}
const html = (state) => watchMarkup(state, { ago });

test("all clear: installed, a live connector checked in recently, and the claim stays modest", () => {
  const state = watch([conn(MINUTE)]);
  assert.equal(state.kind, "clear");
  const page = html(state);
  assert.match(page, /<h1[^>]*>All clear<\/h1>/);
  assert.match(page, /No failed deploys caught so far\. Raphael is watching\./);
  assert.match(page, /GitHub App installed/);
  assert.match(page, /Watching 12 repositories/);
  assert.match(page, /Checked in 1m ago/);
  assert.match(page, /ignis-logo-white\.png/);
  assert.doesNotMatch(page, /health|succe|deploys are/i);
});

test("an unknown repository count is left out, never shown as 0", () => {
  for (const status of ["idle", "loading", "error"]) {
    const state = watch([conn(MINUTE)], { repositories: { status, items: [] } });
    assert.equal(state.kind, "clear", status);
    assert.doesNotMatch(html(state), /Watching|\d+ repositor/);
    assert.match(html(state), /GitHub App installed/);
  }
  assert.match(html(watch([conn(MINUTE)], { repositories: repos(1) })), /Watching 1 repository</);
});

test("a list known to be empty is not all clear: nothing is being watched", () => {
  const state = watch([conn(MINUTE)], { repositories: repos(0) });
  assert.equal(state.kind, "unwatched");
  assert.doesNotMatch(html(state), /All clear|is watching/);
});

test("the threshold decides between connected and quiet", () => {
  assert.equal(watch([conn(RECENT_CHECK_IN_MS)]).kind, "clear");
  const state = watch([conn(RECENT_CHECK_IN_MS + 1000)]);
  assert.equal(state.kind, "quiet");
  assert.match(html(state), /Ignis has gone quiet/);
  assert.match(html(state), /Last checked in 5m ago/);
  assert.doesNotMatch(html(state), /All clear/);
});

test("a revoked connector never counts as connected, however recent", () => {
  const revoked = conn(MINUTE, { revoked_at: at(0) });
  const state = watch([revoked]);
  assert.equal(state.kind, "quiet");
  assert.match(html(state), /was revoked/);
  assert.match(html(state), /Last checked in 1m ago/);
  const replaced = watch([revoked, conn(null, { connector_id: "conn_2" })]);
  assert.equal(replaced.kind, "quiet");
  assert.match(html(replaced), /replacement hasn’t checked in yet/);
  assert.equal(watch([revoked, conn(2 * MINUTE)]).kind, "clear");
  const stale = watch([revoked, conn(60 * MINUTE)]);
  assert.equal(stale.kind, "quiet");
  assert.match(html(stale), /Last checked in 60m ago/);
});

test("an old list expires to checking, not to all clear or quiet", () => {
  const seen = [conn(10 * MINUTE)];
  assert.equal(watch(seen, { checkedAt: NOW - 9 * MINUTE }).kind, "checking");
  assert.equal(watch(seen, { checkedAt: NOW }).kind, "quiet");
});

test("while connectors load or fail nothing is claimed about Ignis", () => {
  for (const [status, kind, title] of [["idle", "checking", /Checking on Ignis/], ["loading", "checking", /Checking on Ignis/], ["error", "unknown", /Couldn’t check on Ignis/]]) {
    const state = watch([], { status });
    assert.equal(state.kind, kind);
    assert.match(html(state), title);
    assert.doesNotMatch(html(state), /All clear|Ignis connected|Checked in/);
  }
});

test("unfinished setup keeps the existing guidance", () => {
  assert.equal(watch([]).kind, "setup");
  assert.equal(watch([conn(null)]).kind, "setup");
  assert.equal(watch([], { who: { github_login: "octo", tenants: [] } }).kind, "setup");
});

test("the connector list records when it was last confirmed, even when nothing changed", async () => {
  let fail = false;
  const list = async () => { if (fail) throw new Error("down"); return { connectors: [conn(MINUTE)] }; };
  const integrations = createIntegrations({ api: { list } });
  assert.equal(integrations.state.checkedAt, 0);
  await integrations.load();
  assert.ok(integrations.state.checkedAt > 0);
  integrations.state.checkedAt = 1;
  await integrations.load({ quiet: true });
  assert.ok(integrations.state.checkedAt > 1);
  integrations.state.checkedAt = 1;
  fail = true;
  await integrations.load({ quiet: true });
  assert.equal(integrations.state.checkedAt, 1);
  integrations.reset();
  assert.equal(integrations.state.checkedAt, 0);
});

test("nothing needs you: only with real, complete runs and none waiting on a person", () => {
  const run = (status) => ({ run_id: status, status, updated_at: at(0), repository: { owner: "o", name: "r" } });
  const quiet = [run("running"), run("cancelled")];
  assert.equal(nothingNeedsYou({ runs: quiet }), true);
  assert.equal(nothingNeedsYou({ runs: [] }), false);
  assert.equal(nothingNeedsYou({ runs: quiet, capped: true }), false);
  assert.equal(nothingNeedsYou({ runs: quiet, stale: true }), false);
  for (const status of ["escalated", "failed_closed", "success_draft_pr_ready", "success_fix_proposed"]) assert.equal(nothingNeedsYou({ runs: [...quiet, run(status)] }), false, status);
  // The header says it, so the list beneath does not say it again.
  assert.doesNotMatch(listsMarkup({ runs: quiet, calm: true, ago }), /Nothing needs you/);
  assert.match(listsMarkup({ runs: quiet, ago }), /Nothing needs you right now/);
});
