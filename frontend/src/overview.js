// Grouped overview: which runs belong to each group, what each summary card says,
// and the markup for the cards. Pure so tests can import it. Every figure comes from
// data the console already holds; anything without a source shows as unavailable.

const IGNIS = `<img class="ignis-mark" src="/brands/ignis-logo-white.png" alt="" aria-hidden="true">`;

export const GROUPS = [
  { id: "attention", title: "Needs attention", icon: "warning", about: "Escalated and failed-closed runs waiting for a person.", empty: "Nothing needs you right now", statuses: ["escalated", "failed_closed"] },
  { id: "progress", title: "In progress", icon: "hourglass-medium", about: "Pending and running investigations.", empty: "Nothing is running", statuses: ["pending", "running"] },
  { id: "review", title: "Ready for review", icon: "git-pull-request", about: "Draft pull requests and proposed fixes.", empty: "No fixes waiting for review", statuses: ["success_draft_pr_ready", "success_fix_proposed"] },
  { id: "recent", title: "Recent runs", icon: "clock-counter-clockwise", about: "Every run, newest first.", empty: "No runs yet" },
  { id: "safety", title: "Safety and delivery", icon: "shield-check", about: "What was delivered live and what stayed a dry run.", empty: "No deliveries recorded yet" },
];

export const group = (id) => GROUPS.find((item) => item.id === id);

// The open view lives in the URL hash, so reload and the browser's back button keep it.
export function parseView(hash) {
  const id = /^#overview\/([a-z]+)$/.exec(hash || "")?.[1];
  return id === "all" || group(id) ? id : "summary";
}

export const viewHash = (view) => (view === "summary" ? "#overview" : `#overview/${view}`);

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

// One entry per group: a count and the single most important run behind it.
export function summarize({ runs, records = {}, loading = false, capped = false, publishModes = null }) {
  const waiting = loading && !runs.length;
  return GROUPS.map((meta) => {
    if (meta.id === "safety") {
      const facts = deliveryFacts(runs, records, publishModes);
      const latest = deliveries(runs, records)[0];
      return { ...meta, waiting, facts, count: waiting ? null : facts.total, countText: facts.total == null ? "" : String(facts.total), run: latest?.run || null, note: latest ? deliveryNote(latest) : "" };
    }
    const list = groupRuns(meta.id, runs, records);
    const run = list[0] || null;
    const countText = `${list.length}${capped && meta.id === "recent" ? "+" : ""}`;
    // A fix that was only rehearsed must not read as delivered.
    const delivery = meta.id === "review" && run ? deliveries([run], records)[0] : null;
    return { ...meta, waiting, count: waiting ? null : list.length, countText, run, note: delivery?.dry ? deliveryNote(delivery) : "", ignis: meta.id === "progress" ? list.filter((item) => inIgnis(records[item.run_id])).length : 0 };
  });
}

const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[char]));

export const symbol = (name) => `<svg class="ph" viewBox="0 0 256 256" aria-hidden="true"><use href="/icons.svg#${name}"></use></svg>`;

function cardLine(card, { badge, describe }) {
  if (card.waiting) return `<span class="card-line quiet">Loading runs…</span>`;
  if (card.id === "safety" && card.count == null) return `<span class="card-line quiet">Unavailable until a run record is loaded</span>`;
  if (!card.run) return `<span class="card-line quiet">${esc(card.empty)}</span>`;
  const name = `${card.run.repository.owner}/${card.run.repository.name}`;
  const lead = card.ignis ? `<span class="card-ignis">${IGNIS}In Ignis</span>` : badge(card.run.status);
  return `<span class="card-line">${lead}<strong title="${esc(name)}">${esc(name)}</strong><span class="card-note">${esc(card.note || describe(card.run))}</span></span>`;
}

function safetyRows(facts, waiting) {
  const row = (name, value) => `<span class="card-fact"><span>${name}</span><b>${waiting ? "–" : value == null ? "Unavailable" : esc(value)}</b></span>`;
  return `<span class="card-facts">${row("Live", facts.live)}${row("Dry run", facts.dry)}</span>`;
}

export function summaryMarkup(cards, helpers) {
  return `<div class="group-grid">${cards.map((card) => `<button type="button" class="group-card group-${card.id}${card.count ? "" : " empty"}" id="card-${card.id}" data-open-view="${card.id}">
      <span class="card-head"><span class="card-icon">${symbol(card.icon)}</span><span class="card-title">${esc(card.title)}</span><span class="card-count">${card.count == null ? `<span aria-label="Unavailable">–</span>` : esc(card.countText)}</span></span>
      ${card.id === "safety" ? safetyRows(card.facts, card.waiting) : ""}${cardLine(card, helpers)}
    </button>`).join("")}</div>`;
}
