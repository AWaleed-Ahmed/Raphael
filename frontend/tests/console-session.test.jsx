import assert from "node:assert/strict";
import { test } from "node:test";

import { DEMO_IDENTITY, applyTenantSwitch, identityView, pickTenant, roleAllows, userInitials } from "../src/session.js";
import { createDetailCache } from "../src/run-detail.js";

const tenants = [
  { tenant_id: "t-acme", role: "operator", github_login: "acme", account_type: "Organization" },
  { tenant_id: "t-solo", role: "reader", github_login: "solo", account_type: "User" },
];

test("pickTenant keeps a remembered tenant that /v1/me still lists", () => {
  assert.equal(pickTenant(tenants, "t-solo"), "t-solo");
});

test("pickTenant falls back to the first tenant for a stale or missing choice", () => {
  assert.equal(pickTenant(tenants, "t-gone"), "t-acme");
  assert.equal(pickTenant(tenants, ""), "t-acme");
});

test("pickTenant returns nothing when the user has no installation", () => {
  assert.equal(pickTenant([], "t-acme"), "");
  assert.equal(pickTenant(undefined, ""), "");
});

test("roleAllows matches the core's check_interface_auth ordering", () => {
  assert.equal(roleAllows("operator", "operator"), true);
  assert.equal(roleAllows("producer", "operator"), false);
  assert.equal(roleAllows("reader", "operator"), false);
  assert.equal(roleAllows("operator", "producer"), true);
  assert.equal(roleAllows("producer", "producer"), true);
  assert.equal(roleAllows("reader", "producer"), false);
  assert.equal(roleAllows("reader", null), true);
  assert.equal(roleAllows("", "operator"), false);
});

test("userInitials and the demo identity", () => {
  assert.equal(userInitials("octo-cat"), "OC");
  assert.equal(userInitials(""), "?");
  assert.equal(DEMO_IDENTITY.github_login, "demo-user");
  assert.equal(pickTenant(DEMO_IDENTITY.tenants, ""), "demo");
});

test("switching tenant clears the run detail cache, the selected run and usage", async () => {
  const cache = createDetailCache(async (runId) => ({ run_id: runId, tenant: "t-acme" }));
  await cache.load("run-acme", "v1");
  const stored = new Map();
  const storage = { setItem: (key, value) => stored.set(key, value) };
  const state = { me: { tenants }, tenantId: "t-acme", runs: [{ run_id: "run-acme" }], selectedRunId: "run-acme", metrics: { runs_total: 4 }, metricsError: "" };

  assert.equal(applyTenantSwitch({ state, cache, storage, tenantId: "t-solo" }), true);
  assert.equal(state.tenantId, "t-solo");
  assert.equal(stored.get("raphael.tenant"), "t-solo");
  assert.deepEqual(state.runs, []);
  assert.equal(state.selectedRunId, null);
  assert.equal(state.metrics, null);
  assert.equal(cache.status("run-acme@v1"), "idle");
});

test("switching to an unknown or the current tenant changes nothing", async () => {
  const cache = createDetailCache(async (runId) => ({ run_id: runId }));
  await cache.load("run-acme");
  const state = { me: { tenants }, tenantId: "t-acme", runs: [{ run_id: "run-acme" }], selectedRunId: "run-acme" };
  const storage = { setItem: () => { throw new Error("should not write"); } };
  assert.equal(applyTenantSwitch({ state, cache, storage, tenantId: "t-gone" }), false);
  assert.equal(applyTenantSwitch({ state, cache, storage, tenantId: "t-acme" }), false);
  assert.equal(state.selectedRunId, "run-acme");
  assert.equal(cache.status("run-acme"), "ready");
});

test("identityView names the login, the tenant role and the session end", () => {
  const me = { github_login: "octo-cat", expires_at: "2026-12-10T12:00:00Z", tenants };
  assert.deepEqual(identityView(me, tenants[1], { formatDate: () => "Dec 10" }), { initials: "OC", name: "octo-cat", role: "Reader", session: "Session until Dec 10" });
  assert.equal(identityView({ ...me, expires_at: null }, tenants[0]).session, "");
  assert.equal(identityView(me, null).role, "No workspace");
  assert.equal(identityView(DEMO_IDENTITY, DEMO_IDENTITY.tenants[0], { demo: true }).role, "Demo identity");
  assert.equal(identityView(null).name, "Signing in");
});
