// Deploy health: runs bucketed by when they were created, drawn as inline SVG.
// "Detected" is every run; "resolved" ended in a fix; "stopped" was refused safely or escalated.
// Pure so tests can import it; only mountHealth touches the DOM.

export const RANGES = [
  { id: "daily", label: "Daily", size: 14, unit: "day" },
  { id: "weekly", label: "Weekly", size: 12, unit: "week" },
  { id: "monthly", label: "Monthly", size: 12, unit: "month" },
];

const RESOLVED = ["success_draft_pr_ready", "success_fix_proposed"];
const STOPPED = ["escalated", "failed_closed"];

// Buckets follow the reader's own calendar; weeks start on Monday.
export function bucketStart(value, range) {
  const date = new Date(value);
  date.setHours(0, 0, 0, 0);
  if (range === "weekly") date.setDate(date.getDate() - ((date.getDay() + 6) % 7));
  if (range === "monthly") date.setDate(1);
  return date;
}

function step(date, range, count) {
  const next = new Date(date);
  if (range === "monthly") next.setMonth(next.getMonth() + count);
  else next.setDate(next.getDate() + count * (range === "weekly" ? 7 : 1));
  return next;
}

// The window ends at `end` and never starts before the first run in it:
// periods the loaded runs say nothing about are left off rather than drawn as zero.
export function healthSeries(runs, range, end = Date.now()) {
  const { size } = RANGES.find((item) => item.id === range);
  const last = bucketStart(end, range);
  const buckets = Array.from({ length: size }, (_, i) => ({ start: step(last, range, i - size + 1), detected: 0, resolved: 0, stopped: 0 }));
  const index = new Map(buckets.map((bucket, i) => [bucket.start.getTime(), i]));
  let first = size;
  for (const run of runs) {
    const at = new Date(run.created_at);
    if (Number.isNaN(at.getTime())) continue;
    const i = index.get(bucketStart(at, range).getTime());
    if (i === undefined) continue;
    first = Math.min(first, i);
    buckets[i].detected += 1;
    if (RESOLVED.includes(run.status)) buckets[i].resolved += 1;
    if (STOPPED.includes(run.status)) buckets[i].stopped += 1;
  }
  return buckets.slice(first);
}

// Until the reader picks one: the coarsest range with enough points to show a shape.
export function autoRange(runs, end = Date.now()) {
  const lengths = ["monthly", "weekly", "daily"].map((id) => [id, healthSeries(runs, id, end).length]);
  return (lengths.find(([, length]) => length >= 4) || lengths.reverse().find(([, length]) => length >= 2) || ["daily"])[0];
}

export function bucketLabel(start, range, long = false) {
  if (range === "monthly") return new Intl.DateTimeFormat("en", long ? { month: "long", year: "numeric" } : { month: "short" }).format(start);
  const day = new Intl.DateTimeFormat("en", { month: "short", day: "numeric" }).format(start);
  return range === "weekly" && long ? `Week of ${day}` : day;
}

// The next round figure above the data, split into whole-number gridlines.
export function niceScale(max, lines = 4) {
  const raw = Math.max(1, max) / lines;
  const power = 10 ** Math.floor(Math.log10(raw));
  const unit = Math.max(1, [1, 2, 5, 10].map((m) => m * power).find((candidate) => candidate >= raw));
  const top = unit * Math.max(1, Math.ceil(Math.max(1, max) / unit));
  return { top, ticks: Array.from({ length: Math.round(top / unit) + 1 }, (_, i) => i * unit) };
}

// Monotone cubic: smooth, but never dips below a zero or overshoots a peak the data lacks.
export function smoothPath(points) {
  if (!points.length) return "";
  const slopes = points.slice(1).map((p, i) => (p[1] - points[i][1]) / (p[0] - points[i][0] || 1));
  const tangents = points.map((_, i) => {
    const a = slopes[i - 1], b = slopes[i];
    if (a === undefined) return b || 0;
    if (b === undefined) return a;
    return a * b <= 0 ? 0 : 2 / (1 / a + 1 / b);
  });
  const n = (value) => Math.round(value * 100) / 100;
  return points.slice(1).reduce((path, p, i) => {
    const q = points[i];
    const third = (p[0] - q[0]) / 3;
    return `${path} C${n(q[0] + third)} ${n(q[1] + tangents[i] * third)} ${n(p[0] - third)} ${n(p[1] - tangents[i + 1] * third)} ${n(p[0])} ${n(p[1])}`;
  }, `M${n(points[0][0])} ${n(points[0][1])}`);
}

const PAD = { top: 12, right: 12, bottom: 24, left: 36 };
const plural = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;

export function chartLayout(series, width, height) {
  const { top, ticks } = niceScale(Math.max(...series.map((b) => b.detected)));
  const inner = Math.max(1, width - PAD.left - PAD.right);
  const x = (i) => PAD.left + (series.length > 1 ? (i * inner) / (series.length - 1) : inner / 2);
  const y = (value) => PAD.top + (1 - value / top) * (height - PAD.top - PAD.bottom);
  return { ticks, x, y, base: y(0), left: PAD.left, right: width - PAD.right };
}

// Detected wears round markers and resolved square ones, so the lines differ by more than colour.
export const marker = (kind, x, y, extra = "") => (kind === "detected"
  ? `<circle class="hc-dot detected" cx="${x}" cy="${y}" r="4" ${extra}/>`
  : `<rect class="hc-dot resolved" x="${x - 4}" y="${y - 4}" width="8" height="8" rx="1" ${extra}/>`);

export function chartSvg(series, range, width, height) {
  const { ticks, x, y, base, left, right } = chartLayout(series, width, height);
  const line = (key) => smoothPath(series.map((b, i) => [x(i), y(b[key])]));
  const grid = ticks.map((tick) => `<line class="hc-grid" x1="${left}" x2="${right}" y1="${y(tick)}" y2="${y(tick)}"/><text class="hc-tick" x="${left - 8}" y="${y(tick) + 4}" text-anchor="end">${tick}</text>`).join("");
  // Date labels need about 56px each; the newest one always shows.
  const every = Math.max(1, Math.ceil((series.length * 56) / Math.max(1, right - left)));
  const dates = series.map((b, i) => ((series.length - 1 - i) % every ? "" : `<text class="hc-tick" x="${x(i)}" y="${height - 6}" text-anchor="${i === series.length - 1 ? "end" : i === 0 ? "start" : "middle"}">${bucketLabel(b.start, range)}</text>`)).join("");
  const markers = series.length <= 14 ? series.map((b, i) => marker("detected", x(i), y(b.detected)) + marker("resolved", x(i), y(b.resolved))).join("") : "";
  const end = series.length - 1;
  return `<svg class="hc-svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" aria-hidden="true">${grid}${dates}<path class="hc-area" d="${line("stopped")} L${x(end)} ${base} L${x(0)} ${base} Z"/><path class="hc-line detected" d="${line("detected")}"/><path class="hc-line resolved" d="${line("resolved")}"/>${markers}<line class="hc-cross" y1="${PAD.top}" y2="${base}" visibility="hidden"/><g class="hc-focus"></g></svg>`;
}

export function chartSummary(series, range) {
  const total = (key) => series.reduce((sum, b) => sum + b[key], 0);
  const unit = RANGES.find((item) => item.id === range).unit;
  return `${plural(total("detected"), "failure")} detected and ${total("resolved")} resolved over the last ${plural(series.length, unit)}`;
}

function table(series, range) {
  const rows = series.map((b) => `<tr><th scope="row">${bucketLabel(b.start, range, true)}</th><td>${b.detected}</td><td>${b.resolved}</td><td>${b.stopped}</td></tr>`).join("");
  return `<table><thead><tr><th scope="col">Period</th><th scope="col">Detected</th><th scope="col">Resolved</th><th scope="col">Refused or escalated</th></tr></thead><tbody>${rows}</tbody></table>`;
}

// What sits under the title: legend, plot and table, or an honest reason there is no curve.
export function healthBody({ series, range, loading = false, tableOpen = false }) {
  const legend = `<div class="hc-legend"><span><i class="key detected"></i>Detected</span><span><i class="key resolved"></i>Resolved</span><span><i class="key stopped"></i>Refused or escalated</span></div>`;
  if (loading) return `${legend}<div class="hc-plot hc-empty"><strong>Loading runs…</strong></div><div class="hc-table"></div>`;
  if (series.length < 2) {
    const unit = RANGES.find((item) => item.id === range).unit;
    const only = series[0] ? `${plural(series[0].detected, "run")} so far, all in one ${unit}.` : "No runs in this period.";
    return `${legend}<div class="hc-plot hc-empty"><strong>Not enough history for a curve</strong><span>${only} It appears once runs span two ${unit}s.</span></div><div class="hc-table"></div>`;
  }
  return `${legend}<div class="hc-plot" tabindex="0" role="img" aria-label="${chartSummary(series, range)}. Use the arrow keys to read each period."></div><details class="hc-table" ${tableOpen ? "open" : ""}><summary>View as table</summary><div>${table(series, range)}</div></details>`;
}

export function healthCard({ series, range, loading = false, demo = false, tableOpen = false }) {
  const index = RANGES.findIndex((item) => item.id === range);
  const tabs = RANGES.map((item) => `<button type="button" data-range="${item.id}" aria-pressed="${item.id === range}">${item.label}</button>`).join("");
  return `<section class="health-card" aria-labelledby="health-title"><div class="health-head"><div><h2 id="health-title">Deploy health</h2>${demo ? `<p>Demo data: a generated year of history plus the sample runs</p>` : `<p>Runs by the date they were detected</p>`}</div><div class="range-tabs" role="group" aria-label="Chart period" style="--at:${index}">${tabs}<i aria-hidden="true"></i></div></div><div class="health-body">${healthBody({ series, range, loading, tableOpen })}</div></section>`;
}

// Draws the SVG at the plot's real width and wires the crosshair. Returns a disposer.
export function mountHealth(plot, series, range) {
  if (!plot || series.length < 2) return () => {};
  const tip = document.createElement("div");
  tip.className = "hc-tip";
  tip.setAttribute("role", "status");
  let layout, active = -1;

  function draw() {
    const { clientWidth: width, clientHeight: height } = plot;
    if (!width) return;
    layout = chartLayout(series, width, height);
    plot.innerHTML = chartSvg(series, range, width, height);
    plot.append(tip);
    show(active);
  }

  function show(i) {
    active = i;
    const cross = plot.querySelector(".hc-cross");
    const focus = plot.querySelector(".hc-focus");
    if (!cross) return;
    tip.classList.toggle("on", i >= 0);
    cross.setAttribute("visibility", i < 0 ? "hidden" : "visible");
    if (i < 0) { focus.innerHTML = ""; return; }
    const bucket = series[i];
    const x = layout.x(i);
    cross.setAttribute("x1", x);
    cross.setAttribute("x2", x);
    focus.innerHTML = marker("detected", x, layout.y(bucket.detected)) + marker("resolved", x, layout.y(bucket.resolved));
    const title = document.createElement("strong");
    title.textContent = bucketLabel(bucket.start, range, true);
    const rows = [["detected", "Detected"], ["resolved", "Resolved"], ["stopped", "Refused or escalated"]].map(([key, text]) => {
      const row = document.createElement("span");
      const swatch = document.createElement("i");
      swatch.className = `key ${key}`;
      const value = document.createElement("b");
      value.textContent = bucket[key];
      row.append(swatch, value, document.createTextNode(text));
      return row;
    });
    tip.replaceChildren(title, ...rows);
    // Beside the crosshair, on whichever side has room.
    const wide = tip.offsetWidth;
    const rightSide = x + 12 + wide <= plot.clientWidth;
    tip.style.transform = `translateX(${Math.max(0, rightSide ? x + 12 : x - 12 - wide)}px)`;
  }

  const nearest = (clientX) => {
    const at = clientX - plot.getBoundingClientRect().left;
    const i = Math.round(((at - layout.x(0)) / (layout.x(series.length - 1) - layout.x(0))) * (series.length - 1));
    return Math.min(series.length - 1, Math.max(0, i));
  };
  const move = (event) => { if (layout) show(nearest(event.clientX)); };
  plot.addEventListener("pointermove", move);
  plot.addEventListener("pointerdown", move);
  plot.addEventListener("pointerleave", () => { if (document.activeElement !== plot) show(-1); });
  plot.addEventListener("focus", () => { if (active < 0) show(series.length - 1); });
  plot.addEventListener("blur", () => show(-1));
  plot.addEventListener("keydown", (event) => {
    const next = { ArrowLeft: active - 1, ArrowRight: active + 1, Home: 0, End: series.length - 1 }[event.key];
    if (event.key === "Escape") return show(-1);
    if (next === undefined) return;
    event.preventDefault();
    show(Math.min(series.length - 1, Math.max(0, next)));
  });

  draw();
  const observer = new ResizeObserver(() => { if (plot.querySelector(".hc-svg")?.getAttribute("width") !== String(plot.clientWidth)) draw(); });
  observer.observe(plot);
  return () => observer.disconnect();
}

// Demo mode only: a year of invented runs before the samples, the same on every load,
// used by the chart alone and labelled as demo data there.
export function demoHistory(end) {
  let seed = 7;
  const random = () => ((seed = (seed * 48271) % 2147483647) / 2147483647);
  const runs = [];
  for (let ago = 360; ago >= 2; ago -= 1) {
    const season = 1.5 + Math.sin(ago / 21) + 0.6 * Math.sin(ago / 6.5);
    const count = Math.max(0, Math.round(season + (random() - 0.5) * 2));
    for (let i = 0; i < count; i += 1) {
      const at = new Date(end);
      at.setDate(at.getDate() - ago);
      at.setHours(1 + Math.floor(random() * 22), Math.floor(random() * 60), 0, 0);
      const roll = random();
      const fixed = 0.52 + 0.2 * (1 - ago / 360);
      const status = roll < fixed ? (roll < fixed * 0.6 ? "success_draft_pr_ready" : "success_fix_proposed") : roll < fixed + 0.18 ? "escalated" : roll < fixed + 0.3 ? "failed_closed" : "cancelled";
      runs.push({ run_id: `demo-history-${ago}-${i}`, status, created_at: at.toISOString() });
    }
  }
  return runs;
}
