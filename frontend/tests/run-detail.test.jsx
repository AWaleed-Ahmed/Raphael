import assert from "node:assert/strict";
import { test } from "node:test";
import { createDetailCache, detailKey } from "../src/run-detail.js";

test("run detail cache fetches once per run version and dedupes in-flight loads", async () => {
  const calls = [];
  const cache = createDetailCache(async (runId) => { calls.push(runId); return { run_id: runId, evidence: [] }; });
  const key = detailKey("run-a", "2026-08-17T08:00:00Z");
  assert.equal(cache.status(key), "idle");
  const first = cache.load("run-a", "2026-08-17T08:00:00Z");
  assert.equal(cache.status(key), "loading");
  const second = cache.load("run-a", "2026-08-17T08:00:00Z");
  assert.equal(await first, await second);
  assert.equal(cache.status(key), "ready");
  assert.equal(cache.get(key).run_id, "run-a");
  await cache.load("run-a", "2026-08-17T08:00:00Z");
  assert.deepEqual(calls, ["run-a"]);

  // A newer updated_at on the list row means the cached record is stale.
  await cache.load("run-a", "2026-08-17T08:05:00Z");
  assert.deepEqual(calls, ["run-a", "run-a"]);
});

test("run detail cache records failures and retries on the next load", async () => {
  let fail = true;
  const cache = createDetailCache(async (runId) => { if (fail) throw new Error("run not found"); return { run_id: runId }; });
  assert.equal(await cache.load("run-b"), null);
  assert.equal(cache.status("run-b"), "error");
  assert.equal(cache.error("run-b").message, "run not found");
  fail = false;
  assert.equal((await cache.load("run-b")).run_id, "run-b");
  assert.equal(cache.status("run-b"), "ready");
  assert.equal(cache.error("run-b"), undefined);
});
