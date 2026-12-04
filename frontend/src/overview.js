// Grouped overview: which runs belong to each group and the count the sidebar shows. Pure so tests can import it. Every figure comes from
// data the console already holds; anything without a source shows as unavailable.

const IGNIS = `<img class="ignis-mark" src="/brands/ignis-logo-white.png" alt="" aria-hidden="true">`;

export const GROUPS = [
  { id: "attention", title: "Needs attention", icon: "warning", about: "Escalated and failed-closed runs waiting for a person.", empty: "Nothing needs you right now", statuses: ["escalated", "failed_closed"] },
  { id: "progress", title: "In progress", icon: "ignis", about: "Pending and running investigations.", empty: "Nothing is running", statuses: ["pending", "running"] },
  { id: "review", title: "Ready for review", icon: "git-pull-request", about: "Draft pull requests and proposed fixes.", empty: "No fixes waiting for review", statuses: ["success_draft_pr_ready", "success_fix_proposed"] },
  { id: "recent", title: "Recent runs", icon: "clock-counter-clockwise", about: "Every run, newest first.", empty: "No runs yet" },
  { id: "safety", title: "Safety and delivery", icon: "shield-check", about: "What was delivered live and what stayed a dry run.", empty: "No deliveries recorded yet" },
];

export const group = (id) => GROUPS.find((item) => item.id === id);

// The open view lives in the URL hash, so reload and the browser's back button keep it.
// "all" is the Overview itself: every group stacked.
export function parseView(hash) {
  const id = /^#overview\/([a-z]+)$/.exec(hash || "")?.[1];
  return group(id) ? id : "all";
}

export const viewHash = (view) => (view === "all" ? "#overview" : `#overview/${view}`);

// Ignis (the sandbox executor) is working on this run right now. Only a full record says so.
export const inIgnis = (record) => record?.status === "running" && ["reproduce", "validate"].includes(record.current_node);

const newestFirst = (a, b) => new Date(b.updated_at) - new Date(a.updated_at);

// Full records, keyed by run id, that publish (or tried to publish) something.
export function deliveries(runs, records = {}) {
  return [...runs].sort(newestFirst).flatMap((run) => {
    const publish = records[run.run_id]?.publish;
    if (!publish || !(publish.mode || publish.delivery || publish.dry_run != null)) return [];
    const dry = publish.mode === "dry_run" || Boolean(publish.dry_run);
    return [{ run, publish, dry, failed: publish.ok === false }];
  });
}

export function groupRuns(id, runs, records = {}) {
  if (id === "safety") return deliveries(runs, records).map((item) => item.run);
  const statuses = group(id)?.statuses;
  const kept = runs.filter((run) => !statuses || statuses.includes(run.status)).sort(newestFirst);
  if (id === "progress") kept.sort((a, b) => Number(inIgnis(records[b.run_id])) - Number(inIgnis(records[a.run_id])));
  if (id === "review") kept.sort((a, b) => Number(b.status === "success_draft_pr_ready") - Number(a.status === "success_draft_pr_ready"));
  return kept;
}

export function deliveryNote({ publish, dry, failed }) {
  if (failed) return "Publish failed";
  if (dry) return "Dry run, nothing posted";
  if (publish.delivery === "issue_snippet") return "Fix snippet posted live";
  return publish.draft ? "Draft PR opened live" : "Published live";
}

// Live and dry-run totals. publishModes (from GET /v1/metrics) covers every run;
// without it only the full records already loaded can be counted.
export function deliveryFacts(runs, records = {}, publishModes = null) {
  const list = deliveries(runs, records);
  const checked = runs.filter((run) => records[run.run_id]).length;
  if (publishModes) {
    const live = Number(publishModes.live) || 0;
    const dry = Number(publishModes.dry_run) || 0;
    return { live, dry, total: live + dry, source: "All runs" };
  }
  if (!checked) return { live: null, dry: null, total: null, source: "" };
  const dry = list.filter((item) => item.dry).length;
  const live = list.filter((item) => !item.dry && !item.failed).length;
  return { live, dry, total: list.length, source: `${checked} of ${runs.length} run records loaded` };
}

// The figure beside each group in the sidebar, or null where there is no real one yet:
// while runs load, and for deliveries until every record (or /v1/metrics) covers all runs.
export function groupCounts({ runs, records = {}, loading = false, capped = false, publishModes = null }) {
  const waiting = loading && !runs.length;
  return Object.fromEntries(GROUPS.map(({ id }) => {
    if (waiting) return [id, null];
    if (id === "safety") {
      const complete = publishModes || (runs.length && runs.every((run) => records[run.run_id]));
      return [id, complete ? String(deliveryFacts(runs, records, publishModes).total) : null];
    }
    return [id, `${groupRuns(id, runs, records).length}${capped && id === "recent" ? "+" : ""}`];
  }));
}

// Sidebar badges are narrow, so thousands are shortened; the tooltip keeps the exact figure.
export function shortCount(count) {
  const value = parseInt(count, 10);
  if (!(value >= 1000)) return count;
  return `${new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: value < 10000 ? 1 : 0 }).format(value)}${count.endsWith("+") ? "+" : ""}`;
}

export const symbol = (name) => `<svg class="ph" viewBox="0 0 256 256" aria-hidden="true"><use href="/icons.svg#${name}"></use></svg>`;

// Ignis keeps its own logo wherever its work is named.
export const groupIcon = (meta) => (meta.icon === "ignis" ? IGNIS : symbol(meta.icon));
