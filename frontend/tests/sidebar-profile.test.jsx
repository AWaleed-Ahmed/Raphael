import assert from "node:assert/strict";
import { test } from "node:test";
import { loadCollapsed, saveCollapsed } from "../src/sidebar.js";
import { demoMetrics, profileMenuMarkup, sumUsage, usageSection } from "../src/profile-menu.js";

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

test("usage counts each opened run once and never invents spend", () => {
  const records = [
    { run_id: "a", token_and_cost_usage: { model_tokens: 100, estimated_cost_usd: 0.1 } },
    { run_id: "a", token_and_cost_usage: { model_tokens: 300, estimated_cost_usd: 0.3 } },
    { run_id: "b" },
  ];
  assert.deepEqual(sumUsage(records), { runs: 1, tokens: 300, cost: 0.3 });
  const html = usageSection({ metrics: { runs_total: 1200, patch_attempts_total: 3, by_terminal_status: { escalated: 2 }, publish_modes: { dry_run: 1 } }, records: [] });
  for (const text of ["1,200", "Patch attempts", "Escalated", "Runs by publish mode", "Dry run", "Open a run to total"]) assert.ok(html.includes(text), `missing ${text}`);
  assert.ok(!html.includes("Demo values") && !html.includes("Estimated cost"));
});

test("usage states: demo label, loading, error and escaping", () => {
  const metrics = demoMetrics([{ status: "escalated" }, { status: "escalated" }], [{ attempt_count: { patch: 2 }, publish: { mode: "live" } }]);
  assert.deepEqual(metrics, { runs_total: 2, patch_attempts_total: 2, by_terminal_status: { escalated: 2 }, publish_modes: { live: 1 } });
  assert.ok(usageSection({ demo: true, metrics }).includes("Demo values"));
  assert.ok(usageSection({}).includes("Loading usage"));
  assert.ok(usageSection({ error: "<b>nope</b>" }).includes("&lt;b&gt;nope"));
});

test("sign out posts to the logout route and is absent without a session", () => {
  const options = { user: { initials: "AW", name: "Alex Waleed", role: "Administrator" }, icons: { settings: "", signOut: "" } };
  assert.ok(profileMenuMarkup({ ...options, signOut: true }).includes('method="post" action="/auth/logout/"'));
  assert.ok(!profileMenuMarkup({ ...options, signOut: false }).includes("Sign out"));
});
