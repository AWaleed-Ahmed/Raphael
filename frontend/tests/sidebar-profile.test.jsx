import assert from "node:assert/strict";
import { test } from "node:test";
import { loadCollapsed, saveCollapsed } from "../src/sidebar.js";
import { demoMetrics, profileMenuMarkup, usageSection } from "../src/profile-menu.js";

function memoryStorage() {
  const values = new Map();
  return { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, String(value)) };
}

test("sidebar collapse state persists across loads", () => {
  const storage = memoryStorage();
  assert.equal(loadCollapsed(storage), false);
  saveCollapsed(true, storage);
  assert.equal(loadCollapsed(storage), true);
  saveCollapsed(false, storage);
  assert.equal(loadCollapsed(storage), false);
});

test("sidebar collapse state survives blocked storage", () => {
  const blocked = { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("blocked"); } };
  assert.equal(loadCollapsed(blocked), false);
  assert.doesNotThrow(() => saveCollapsed(true, blocked));
});

test("usage shows only runs and patch attempts, with demo, loading and error states", () => {
  const metrics = demoMetrics([{}, {}], [{ attempt_count: { patch: 2 } }, {}]);
  assert.deepEqual(metrics, { runs_total: 2, patch_attempts_total: 2 });
  const html = usageSection({ metrics: { runs_total: 1200, patch_attempts_total: 3, by_terminal_status: { escalated: 2 } } });
  assert.ok(html.includes("1,200") && html.includes("Patch attempts"));
  assert.ok(!html.includes("Escalated") && !html.includes("Demo"));
  assert.ok(usageSection({ demo: true, metrics }).includes("Demo values"));
  assert.ok(usageSection({}).includes("Loading usage"));
  assert.ok(usageSection({ error: "boom" }).includes("unavailable"));
});

test("sign out posts to the logout route and is absent without a session", () => {
  const options = { user: { initials: "AW", name: "Alex Waleed", role: "Administrator" }, icons: { settings: "", signOut: "" } };
  assert.ok(profileMenuMarkup({ ...options, signOut: true }).includes('method="post" action="/auth/logout/"'));
  assert.ok(!profileMenuMarkup({ ...options, signOut: false }).includes("Sign out"));
});
