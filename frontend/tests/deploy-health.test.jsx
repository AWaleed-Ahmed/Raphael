import assert from "node:assert/strict";
import { test } from "node:test";
import { autoRange, chartSvg, demoHistory, healthCard, healthSeries, niceScale, smoothPath } from "../src/deploy-health.js";

const at = (day, status = "escalated") => ({ created_at: new Date(2026, 7, day, 12).toISOString(), status });
const end = new Date(2026, 7, 17, 18);

test("runs are bucketed by creation date into detected, resolved and stopped", () => {
  const series = healthSeries([at(15, "success_draft_pr_ready"), at(15, "failed_closed"), at(17, "success_fix_proposed"), at(17, "running")], "daily", end);
  assert.deepEqual(series.map((b) => [b.start.getDate(), b.detected, b.resolved, b.stopped]), [[15, 2, 1, 1], [16, 0, 0, 0], [17, 2, 1, 0]]);
  assert.equal(healthSeries([at(3), at(17)], "weekly", end).length, 3);
});

test("a curve needs two periods", () => {
  for (const runs of [[], [at(17)]]) {
    const range = autoRange(runs, end);
    const html = healthCard({ series: healthSeries(runs, range, end), range });
    assert.ok(html.includes("Not enough history for a curve") && !html.includes('role="img"'));
  }
});

test("the smooth line never dips below its points", () => {
  const ys = smoothPath([[0, 100], [10, 100], [20, 0], [30, 100]]).match(/-?\d+(\.\d+)?/g).map(Number).filter((_, i) => i % 2);
  assert.ok(ys.every((y) => y >= 0 && y <= 100));
});

test("the axis ends on a whole round number", () => {
  assert.deepEqual(niceScale(0).ticks, [0, 1]);
  assert.deepEqual(niceScale(9).ticks, [0, 5, 10]);
  assert.equal(niceScale(437).top, 600);
});

test("demo history is the same every time, spans months and draws", () => {
  const history = demoHistory(end);
  assert.deepEqual(history, demoHistory(end));
  const series = healthSeries(history, "monthly", end);
  assert.equal(series.length, 12);
  assert.ok(series.every((b) => b.resolved <= b.detected));
  assert.ok(!chartSvg(series, "monthly", 600, 232).includes("NaN"));
});
