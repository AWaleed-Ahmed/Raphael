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
// "overview" is the digest; anything else is one group.
export function parseView(hash) {
  const id = /^#overview\/([a-z]+)$/.exec(hash || "")?.[1];
  return group(id) ? id : "overview";
}

export const viewHash = (view) => (view === "overview" ? "#overview" : `#overview/${view}`);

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
      const complete = publishModes || runs.every((run) => records[run.run_id]);
      return [id, complete ? String(publishModes ? deliveryFacts(runs, records, publishModes).total : deliveries(runs, records).length) : null];
    }
    return [id, `${groupRuns(id, runs, records).length}${capped && id === "recent" ? "+" : ""}`];
  }));
}

// The run the digest names for a group. Attention is about who has waited longest,
// escalations first; the other groups lead with their own order.
export function leadRun(id, runs, records = {}) {
  const list = groupRuns(id, runs, records);
  if (id !== "attention") return list[0] || null;
  const oldest = [...list].reverse();
  return oldest.find((run) => run.status === "escalated") || oldest[0] || null;
}

// One digest row per group: its count, the run worth naming and, when there is none, why.
export function digest({ runs, records = {}, loading = false, capped = false, publishModes = null }) {
  const counts = groupCounts({ runs, records, loading, capped, publishModes });
  const waiting = loading && !runs.length;
  return GROUPS.map((meta) => {
    const run = waiting ? null : leadRun(meta.id, runs, records);
    // A fix that was only rehearsed must not read as delivered.
    const delivery = run && (meta.id === "safety" || meta.id === "review") ? deliveries([run], records)[0] : null;
    const note = delivery && (meta.id === "safety" || delivery.dry) ? deliveryNote(delivery) : "";
    const unknown = meta.id === "safety" && runs.length && counts.safety == null;
    const quiet = waiting ? "Loading runs…" : run ? "" : unknown ? "Not all run records are loaded yet" : meta.empty;
    return { ...meta, count: counts[meta.id], run, note, quiet, ignis: meta.id === "progress" && inIgnis(records[run?.run_id]) };
  });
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

// A row is one button for its group, with the named run as a second button on top.
export function digestMarkup(rows, { badge, describe }) {
  return `<ul class="digest">${rows.map((row) => {
    const name = row.run ? `${row.run.repository.owner}/${row.run.repository.name}` : "";
    const lead = row.ignis ? `<span class="digest-ignis">${IGNIS}In Ignis</span>` : row.run ? badge(row.run.status) : "";
    const line = row.run
      ? `<button type="button" class="digest-run" data-open-run="${esc(row.run.run_id)}" data-run-group="${row.id}" title="Open ${esc(name)}">${lead}<strong><span class="digest-owner">${esc(row.run.repository.owner)}/</span>${esc(row.run.repository.name)}</strong><span>${esc(row.note || describe(row.run))}</span></button>`
      : `<span class="digest-quiet">${esc(row.quiet)}</span>`;
    const count = row.count == null ? "unavailable" : row.count;
    return `<li class="digest-row ${row.count && row.count !== "0" ? "" : "empty"}" data-digest="${row.id}"><button type="button" class="digest-open" data-open-view="${row.id}" aria-label="${esc(row.title)}, ${esc(count)}"></button><span class="card-icon">${groupIcon(row)}</span><span class="digest-title">${esc(row.title)}</span>${line}<span class="digest-count" aria-hidden="true">${row.count == null ? "–" : esc(row.count)}</span></li>`;
  }).join("")}</ul>`;
}

const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[char]));
