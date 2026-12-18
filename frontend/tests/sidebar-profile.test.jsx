import assert from "node:assert/strict";
import { test } from "node:test";
import { loadCollapsed, saveCollapsed } from "../src/sidebar.js";
import { demoMetrics, profileHeadMarkup, profileMenuMarkup, usageSection } from "../src/profile-menu.js";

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

test("usage shows the figures /v1/metrics reports, with loading and error states", () => {
  const metrics = demoMetrics([{ status: "escalated" }, { status: "success_fix_proposed" }], [{ attempt_count: { patch: 2 } }, {}]);
  assert.deepEqual(metrics, { runs_total: 2, by_terminal_status: { escalated: 1, success_fix_proposed: 1 }, patch_attempts_total: 2 });
  const html = usageSection({ metrics: { runs_total: 1200, patch_attempts_total: 3, avg_run_duration_seconds: 125, by_terminal_status: { escalated: 2, success_fix_proposed: 5 }, feedback: { events_total: 4 } } });
  for (const text of ["1,200", "Patch attempts", "Fixes ready", "Needed a person", "2m 05s", "Verdicts"]) assert.ok(html.includes(text), text);
  assert.ok(usageSection({}).includes("Loading usage"));
  assert.ok(usageSection({ error: "boom" }).includes("unavailable"));
});

test("profile menu lists its actions and log out posts only with a session", () => {
  const options = { user: { initials: "AW", name: "Alex Waleed", role: "Administrator" }, icons: {} };
  const proxied = profileMenuMarkup({ ...options, signOut: true, sample: true });
  for (const text of ["Profile", "Usage", "Personalization", "Settings", "Help", "Log out"]) assert.ok(proxied.includes(`<span>${text}</span>`), `missing ${text}`);
  assert.ok(proxied.includes('method="post" action="/auth/logout/"'));
  assert.ok(!profileMenuMarkup({ ...options, signOut: false }).includes("<form"));
});

test("profile head shows the session end only when it is known", () => {
  const user = { initials: "OC", name: "octo-cat", role: "Operator" };
  assert.ok(!profileHeadMarkup(user).includes("Session until"));
  assert.ok(profileHeadMarkup({ ...user, session: "Session until Dec 10" }).includes("<span title=\"Session until Dec 10\">Session until Dec 10</span>"));
  assert.ok(profileHeadMarkup({ ...user, name: "<b>x</b>" }).includes("&lt;b&gt;x&lt;/b&gt;"));
});
