import assert from "node:assert/strict";
import { test } from "node:test";

import { deleteReady, deleteSummary, demoVerdict, fetchSafety, fetchWebhookToken, plainCheck, publishModeFromVerdict, settingsView, verdictSummary } from "../src/settings.js";

const tenants = [{ tenant_id: "gh-1", role: "operator", github_login: "acme", account_type: "Organization" }, { tenant_id: "gh-2", role: "reader", github_login: "solo", account_type: "User" }];
const base = { me: { github_login: "octo" }, tenant: tenants[0], tenants, tenantId: "gh-1", session: "Session until Dec 10", operator: true, proxied: true, demo: false, safety: null, token: null, deleting: null };
const dry = { go: true, checks: [{ id: "partner_mode_set", ok: true, detail: "x" }, { id: "no_auto_merge_configured", ok: true, detail: "y" }] };
const live = { go: false, checks: [{ id: "partner_mode_set", ok: true }, { id: "live_allowlist_narrow", ok: false, detail: "z" }, { id: "live_token_present", ok: true }] };

test("publish mode comes from whether the live_* checks exist", () => {
  assert.equal(publishModeFromVerdict(dry), "dry_run");
  assert.equal(publishModeFromVerdict(live), "live");
  assert.equal(publishModeFromVerdict(null), null);
  assert.equal(publishModeFromVerdict({}), null);
});

test("checks read in plain language and unknown ids still render", () => {
  const failing = plainCheck({ id: "llm_default_off_for_pilot", ok: false, detail: "RAPHAEL_LLM_DIAGNOSIS=1" });
  assert.equal(failing.ok, false);
  assert.match(failing.title, /model diagnosis is off/);
  assert.match(failing.note, /Turn RAPHAEL_LLM_DIAGNOSIS off/);
  assert.match(plainCheck({ id: "no_auto_merge_configured", ok: true }).note, /never merges/);
  const unknown = plainCheck({ id: "brand_new_check", ok: false, detail: "something" });
  assert.equal(unknown.title, "brand new check");
  assert.equal(unknown.note, "something");
  assert.equal(verdictSummary(live).headline, "1 of 3 safety checks needs attention");
  assert.equal(verdictSummary(dry).headline, "All safety checks pass");
});

test("a NO-GO 409 still gives the verdict; 403 and failures map to states", async () => {
  const fail = (status, payload, code) => async () => { throw Object.assign(new Error("nope"), { status, payload, code }); };
  assert.deepEqual(await fetchSafety(async () => dry), { status: "ready", verdict: dry });
  assert.deepEqual(await fetchSafety(fail(409, live)), { status: "ready", verdict: live });
  assert.deepEqual(await fetchSafety(fail(403, {}, "forbidden")), { status: "forbidden" });
  assert.deepEqual(await fetchSafety(fail(500, {})), { status: "error", message: "nope" });
});

test("the webhook token fetch reports unconfigured and forbidden separately", async () => {
  const fail = (status, code) => async () => { throw Object.assign(new Error("m"), { status, code }); };
  assert.deepEqual(await fetchWebhookToken(async () => ({ token: "whk_1" })), { status: "ready", token: "whk_1" });
  assert.equal((await fetchWebhookToken(fail(503, "unavailable"))).status, "unavailable");
  assert.equal((await fetchWebhookToken(fail(403, "forbidden"))).status, "forbidden");
  assert.equal((await fetchWebhookToken(fail(500))).status, "error");
});

test("deleting needs the exact workspace id typed", () => {
  assert.equal(deleteReady("gh-1", "gh-1"), true);
  assert.equal(deleteReady(" gh-1 ", "gh-1"), true);
  assert.equal(deleteReady("GH-1", "gh-1"), false);
  assert.equal(deleteReady("", "gh-1"), false);
  assert.equal(deleteReady("gh-1", ""), false);
  assert.equal(deleteSummary({ counts: { runs: 4, feedback: 0, connectors: 1 } }), "4 runs, 1 connectors");
  assert.equal(deleteSummary({}), "No records were left to delete");
});

test("an operator sees every section; the token stays hidden until revealed", () => {
  const html = settingsView({ ...base, safety: { status: "ready", verdict: dry } });
  for (const text of ["Your account", "octo", "Operator", "Workspace", "Dry run: nothing is posted to GitHub", "How to turn publishing on", "Safety checks", "All safety checks pass", "Webhook bearer", "Delete this workspace’s data", "Sign out", 'action="/auth/logout/"']) assert.ok(html.includes(text), text);
  assert.ok(html.includes("data-settings-reveal-token") && !html.includes("data-secret"));
  assert.ok(html.includes("data-tenant-select-settings") && html.includes("solo"));
  const shown = settingsView({ ...base, token: { status: "ready", token: "whk_secret", shown: true } });
  assert.ok(shown.includes("whk_secret") && shown.includes("data-settings-copy-token") && shown.includes("data-settings-hide-token"));
  assert.ok(!settingsView(base).includes("whk_secret"));
});

test("live publishing reads as live and drops the how-to", () => {
  const html = settingsView({ ...base, safety: { status: "ready", verdict: live } });
  assert.ok(html.includes("Live: allowlisted fixes open draft pull requests") && !html.includes("How to turn publishing on"));
  assert.ok(html.includes("Needs attention") && html.includes("Narrow RAPHAEL_LIVE_PUBLISH_FAILURE_CLASSES"));
});

test("non-operators see no checks, token or delete control", () => {
  const html = settingsView({ ...base, operator: false, tenant: tenants[1], tenantId: "gh-2" });
  assert.ok(html.includes("Reader") && html.includes("view only"));
  assert.ok(!html.includes("data-settings-reveal-token") && !html.includes("data-delete-confirm") && !html.includes("set-checks"));
  assert.equal((html.match(/Only operators can/g) || []).length, 4);
  assert.ok(html.includes("Sign out"));
});

test("the delete button stays disabled until the id matches, and shows errors", () => {
  assert.ok(/data-delete-submit\s+disabled/.test(settingsView(base)));
  assert.ok(!/data-delete-submit\s+disabled/.test(settingsView({ ...base, deleting: { typed: "gh-1" } })));
  assert.ok(/data-delete-submit\s+disabled/.test(settingsView({ ...base, deleting: { typed: "gh-1", busy: true } })));
  assert.ok(settingsView({ ...base, deleting: { typed: "x", error: "Too many actions" } }).includes("Too many actions"));
});

test("safety states: loading, error with retry, forbidden, unconfigured token", () => {
  assert.ok(settingsView({ ...base, safety: { status: "loading" } }).includes("Loading the checks"));
  const error = settingsView({ ...base, safety: { status: "error", message: "core down" } });
  assert.ok(error.includes("core down") && error.includes("data-settings-reload"));
  assert.ok(settingsView({ ...base, safety: { status: "forbidden" } }).includes("operator role"));
  assert.ok(settingsView({ ...base, token: { status: "unavailable", message: "Webhook tokens are not configured on this core." } }).includes("not configured"));
  assert.ok(demoVerdict.checks.some((check) => !check.ok));
});

test("no section markup uses a banned glyph or hardcoded colour", () => {
  const html = settingsView({ ...base, safety: { status: "ready", verdict: dry } });
  assert.ok(!html.includes("✦") && !/#[0-9a-f]{3,8}\b/i.test(html));
});

test("publish mode reads from /v1/me for every role, and falls back to the verdict for operators", () => {
  const forReader = (me, over = {}) => settingsView({ ...base, me, operator: false, tenant: tenants[1], tenantId: "gh-2", ...over });
  assert.match(forReader({ publish_mode: "dry_run" }), /Dry run: nothing is posted to GitHub/);
  assert.match(forReader({ publish_mode: "live" }), /Live: allowlisted fixes open draft pull requests/);
  assert.match(forReader({}), /Only operators can see the publishing mode/);
  // The field wins over the verdict.
  assert.match(settingsView({ ...base, me: { publish_mode: "dry_run" }, safety: { status: "ready", verdict: live } }), /Dry run: nothing is posted/);
  assert.match(settingsView({ ...base, safety: { status: "ready", verdict: live } }), /Live: allowlisted/);
});
