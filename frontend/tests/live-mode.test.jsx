import assert from "node:assert/strict";
import test from "node:test";
import { resolveMode, runsFailed, runsLoaded } from "../src/mode.js";
import { loadErrorCard, noRunsBanner, noRunsCard, staleNote } from "../src/live-states.js";
import { profileMenuMarkup } from "../src/profile-menu.js";

test("demo mode needs the explicit opt-in; a missing variable is not one", () => {
  assert.equal(resolveMode({}).demo, false);
  assert.equal(resolveMode({ VITE_RAPHAEL_API_URL: "" }).demo, false);
  assert.equal(resolveMode({ VITE_RAPHAEL_DEMO: "0" }).demo, false);
  assert.equal(resolveMode({ VITE_RAPHAEL_DEMO: "1" }).demo, true);
  assert.equal(resolveMode({ VITE_RAPHAEL_DEMO: "true" }).demo, true);
});

test("a configured core always wins over the demo flag", () => {
  const mode = resolveMode({ VITE_RAPHAEL_DEMO: "1", VITE_RAPHAEL_API_URL: "/api/core/" });
  assert.equal(mode.demo, false);
  assert.equal(mode.apiBase, "/api/core");
});

test("a failed runs load records an error and never substitutes sample runs", () => {
  const state = { runs: [], loadError: "" };
  runsFailed(state, new Error("Request failed (502)"));
  assert.deepEqual(state.runs, []);
  assert.equal(state.loadError, "Request failed (502)");
  runsLoaded(state, [{ run_id: "real-1" }]);
  assert.equal(state.loadError, "");
  runsFailed(state, null);
  assert.deepEqual(state.runs, [{ run_id: "real-1" }]);
  assert.ok(state.loadError);
});

test("error card has a retry; empty card points at Ignis and the GitHub App", () => {
  const error = loadErrorCard({ message: "Request failed (502)" });
  assert.match(error, /data-action="refresh"/);
  assert.match(error, /Request failed \(502\)/);
  assert.doesNotMatch(error, /run-kgroot|demo/i);
  const empty = noRunsCard({ appSlug: "raphael-app" });
  assert.match(empty, /href="#integrations"/);
  assert.match(empty, /Connect Ignis/);
  assert.match(empty, /ignis-logo-white\.png/);
  assert.match(empty, /github\.com\/apps\/raphael-app\/installations\/new/);
  assert.doesNotMatch(noRunsCard(), /github\.com\/apps/);
  const banner = noRunsBanner({ appSlug: "raphael-app" });
  assert.match(banner, /No runs yet/);
  assert.match(banner, /href="#integrations"/);
  assert.match(banner, /github\.com\/apps\/raphael-app\/installations\/new/);
  assert.match(staleNote("x"), /out of date/);
});

test("the empty state stops asking for what is already done", () => {
  const ready = noRunsCard({ appSlug: "raphael-app", ignisConnected: true, appInstalled: true });
  assert.match(ready, /Ignis is connected/);
  assert.match(ready, /Everything is set up/);
  assert.doesNotMatch(ready, /Connect Ignis/);
  assert.doesNotMatch(ready, /installations\/new/);
  assert.doesNotMatch(ready, /install-actions/);
  const appOnly = noRunsCard({ appSlug: "raphael-app", appInstalled: true });
  assert.match(appOnly, /Connect Ignis/);
  assert.doesNotMatch(appOnly, /installations\/new/);
});

test("the profile menu offers the sample run only when it is wired (demo)", () => {
  const icons = { profile: "", usage: "", personalize: "", settings: "", help: "", logOut: "" };
  const user = { initials: "A", name: "a", role: "r", session: "" };
  assert.doesNotMatch(profileMenuMarkup({ user, signOut: true, icons }), /sample run|data-sample-run/i);
  assert.match(profileMenuMarkup({ user, signOut: true, icons, sample: true }), /Watch a sample run/);
});
