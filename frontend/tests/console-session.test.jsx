import assert from "node:assert/strict";
import { test } from "node:test";

import { DEMO_IDENTITY, pickTenant, roleAllows, userInitials } from "../src/session.js";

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
