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
// "overview" is the Overview page; anything else is one group.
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

// How a finished fix was delivered. List rows carry no publish record, but their terminal reason
// already separates a dry run from a live delivery; anything else stays unclaimed.
const REASON_NOTES = { draft_pr_opened: "Draft PR opened live", fix_snippet_posted: "Fix snippet posted live", draft_pr_dry_run: "Dry run, nothing posted", fix_snippet_dry_run: "Dry run, nothing posted", fix_snippet_prepared: "Dry run, nothing posted" };
export function reviewNote(run, record) {
  const delivery = record && deliveries([run], { [run.run_id]: record })[0];
  return delivery ? deliveryNote(delivery) : REASON_NOTES[run.terminal_reason] || "Open the run to see how it was delivered";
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

// The breakdown beside a group's title. A zero is left out, so a group that is empty or still
// loading claims nothing.
export function groupPills(id, runs, records = {}, facts = {}) {
  const count = (status) => runs.filter((run) => run.status === status).length;
  // Only full records say who is in the sandbox, so that figure waits until every running run has one.
  const known = runs.every((run) => run.status !== "running" || records[run.run_id]);
  // A dry run posted nothing, so it never counts as a pull request or a proposed fix.
  const dry = runs.filter((run) => reviewNote(run, records[run.run_id]).startsWith("Dry run"));
  const ready = (status) => runs.filter((run) => run.status === status && !dry.includes(run)).length;
  const pills = {
    attention: [["warning", count("escalated"), "Escalated"], ["danger", count("failed_closed"), "Failed closed"]],
    progress: [["accent", known ? runs.filter((run) => inIgnis(records[run.run_id])).length : 0, "In Ignis sandbox", IGNIS], ["", count("pending"), "Waiting to start"]],
    review: [["success", ready("success_draft_pr_ready"), "Draft PR ready"], ["", ready("success_fix_proposed"), "Fix proposed"], ["", dry.length, "Dry run"]],
    safety: [["success", facts.live, "Live"], ["", facts.dry, "Dry run"]],
  }[id] || [];
  const shown = pills.filter(([, total]) => total);
  return shown.length ? `<div class="group-pills" role="group" aria-label="Breakdown">${shown.map(([tone, total, text, mark]) => `<span class="group-pill ${tone}">${mark || `<i aria-hidden="true"></i>`}${total} ${text}</span>`).join("")}</div>` : "";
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

// --- Overview page: three short run lists and the History feed ---------------------

export const LIST_ROWS = 4;
export const LISTS = [
  { id: "review", title: "Fixes ready for you", empty: "No fixes waiting for review" },
  { id: "progress", title: "Ignis working", empty: "Nothing is running", mark: IGNIS },
  { id: "attention", title: "Needs attention", empty: "Nothing needs you right now" },
];

const STAGES = { ingest: "Reading the alert", evidence: "Collecting evidence", diagnose: "Diagnosing", reproduce: "Reproducing in sandbox", localize: "Locating the fault", patch: "Writing the patch", validate: "Validating in sandbox", publish_or_escalate: "Preparing delivery" };
export const stageName = (run, record) => (run.status === "pending" ? "Waiting to start" : STAGES[record?.current_node] || "Running");

const words = (value) => String(value || "").replaceAll("_", " ").replace(/^\w/, (char) => char.toUpperCase());
const repoName = (run) => `${run.repository?.owner}/${run.repository?.name}`;

// History sentences have no room for a very long repository: keep how the owner starts and
// both ends of the name. The full name stays in the tooltip.
export function shortRepo(full) {
  if (full.length <= 36) return full;
  const [owner, ...rest] = full.split("/");
  const name = rest.join("/");
  const head = owner.length > 13 ? `${owner.slice(0, 12)}…` : owner;
  return `${head}/${name.length > 24 ? `${name.slice(0, 11)}…${name.slice(-11)}` : name}`;
}

function listRow(id, run, record, ago) {
  const failure = run.failure_class ? words(run.failure_class) : "No failure class yet";
  let mark = symbol("git-pull-request"), detail = failure, pill = `<span class="ov-pill primary">Review your fix</span>`;
  if (id === "review") {
    const delivery = record && deliveries([run], { [run.run_id]: record })[0];
    if (delivery && (delivery.dry || delivery.failed)) detail = `${deliveryNote(delivery)} · ${failure}`;
  } else if (id === "progress") {
    mark = inIgnis(record) ? IGNIS : symbol(run.status === "pending" ? "clock-counter-clockwise" : "magnifying-glass");
    pill = `<span class="ov-pill">${stageName(run, record)}</span>`;
  } else {
    const reason = run.terminal_reason || record?.terminal_reason;
    mark = symbol("warning");
    detail = `${reason ? words(reason) : "No reason recorded"} · ${failure}`;
    pill = `<span class="ov-pill ${run.status === "failed_closed" ? "risk" : "attention"}">${run.status === "failed_closed" ? "Failed closed" : "Escalated"}</span>`;
  }
  const name = repoName(run);
  return `<li><button type="button" class="ov-row" data-open-run="${esc(run.run_id)}" data-run-group="${id}"><span class="ov-icon ${id}">${mark}</span><span class="ov-text"><strong title="${esc(name)}"><span>${esc(run.repository?.owner)}/</span><b>${esc(run.repository?.name)}</b></strong><span title="${esc(detail)}">${esc(detail)}</span></span><time datetime="${esc(run.updated_at)}">${esc(ago(run.updated_at))}</time>${pill}</button></li>`;
}

const skeleton = (count, classes) => `<ul class="${classes}" aria-hidden="true">${"<li><span class=\"ov-skeleton\"></span></li>".repeat(count)}</ul>`;

// Nothing waits on a person: no stopped run and no fix to review. Silent while that is not
// certain, i.e. with no runs, only the newest runs loaded, or a refresh that failed.
export const nothingNeedsYou = ({ runs, capped = false, stale = false }) =>
  runs.length > 0 && !capped && !stale && !groupRuns("attention", runs).length && !groupRuns("review", runs).length;

// `calm`: the page header already says nothing needs you, so the list doesn't repeat it.
export function listsMarkup({ runs, records = {}, loading = false, calm = false, ago }) {
  const waiting = loading && !runs.length;
  return LISTS.map((list) => {
    const found = groupRuns(list.id, runs, records);
    const all = !waiting && found.length ? `<button type="button" class="ov-all" data-open-view="${list.id}" aria-label="See all ${found.length} in ${esc(group(list.id).title)}">See all ${found.length}</button>` : "";
    const body = waiting ? skeleton(2, "ov-rows")
      : found.length ? `<ul class="ov-rows">${found.slice(0, LIST_ROWS).map((run) => listRow(list.id, run, records[run.run_id], ago)).join("")}</ul>`
      : `<p class="ov-quiet">${calm && list.id === "attention" ? "No escalated or failed-closed runs" : list.empty}</p>`;
    return `<section class="ov-list" data-list="${list.id}" aria-labelledby="list-${list.id}"><header><h2 id="list-${list.id}">${list.mark || ""}${list.title}</h2>${all}</header>${body}</section>`;
  }).join("");
}

// One audit event as a sentence, or null for bookkeeping nobody needs to read.
// A replayed recording never reads as Ignis having run anything.
function narrate({ node, event }, record, name) {
  const replay = record?.sandbox_mode === "recorded_stub" || event === "recorded_stub";
  const key = `${node}.${event}`;
  if (key === "ingest.accepted" || key === "ingest.normalized") return [`Failure picked up on ${name}`, "magnifying-glass"];
  if (key === "evidence.collected") return [`Evidence collected for ${name}`, "stack"];
  if (key === "diagnose.selected" || key === "diagnose.ranked") return [`Likely cause found for ${name}`, "crosshair"];
  if (key === "diagnose.human_review") return [`Diagnosis asked for a person on ${name}`, "warning", "attention"];
  if (node === "reproduce" && ["reproduced", "observed", "recorded_stub"].includes(event)) {
    if (replay) return [`Recorded reproduction replayed for ${name}`, "arrow-counter-clockwise"];
    return [record?.reproduction_result?.reproduced === false ? "Ignis could not reproduce the failure" : "Ignis reproduced the failure in a sandbox", "ignis"];
  }
  if (key === "localize.ranked" || key === "localize.completed") return [`Fault located in ${name}`, "file-code"];
  if (key === "patch.proposed" || key === "patch.policy_allowed") return [`Patch written for ${name}`, "file-code"];
  if (key === "patch.policy_denied" || key === "patch.policy_rejected") return [`Policy rejected a patch for ${name}`, "shield-check", "attention"];
  if (key === "patch.refused") return [`Raphael declined to patch ${name}`, "shield-check", "attention"];
  if (key === "validate.passed" || key === "validate.repeatability_passed") return replay ? [`Fix checked against a recording for ${name}`, "check", "verified"] : ["Ignis validated the fix in a sandbox", "ignis", "verified"];
  if (key === "validate.failed") return replay ? [`Fix failed its recorded check for ${name}`, "warning", "risk"] : ["The fix did not pass validation in Ignis", "ignis", "risk"];
  if (key === "interface.feedback") return [`Verdict recorded on ${name}`, "check"];
  return null;
}

function statusLine(run, record, name) {
  const dry = record && deliveries([run], { [run.run_id]: record })[0]?.dry;
  const lines = {
    success_draft_pr_ready: [`Draft PR ready for ${name}`, "git-pull-request", "verified"],
    success_fix_proposed: [dry ? `Fix prepared for ${name}, nothing posted` : `Fix proposed for ${name}`, "git-pull-request", "verified"],
    escalated: [`${name} handed to a person`, "warning", "attention"],
    failed_closed: [`Raphael stopped safely on ${name}`, "shield-check", "risk"],
    cancelled: [`Run for ${name} cancelled`, "minus"],
  };
  if (lines[run.status]) return { at: run.updated_at, line: lines[run.status] };
  if (record?.audit_events?.length) return null;
  return { at: run.created_at, line: [run.status === "pending" ? `${name} is waiting to start` : `Investigation started on ${name}`, "clock-counter-clockwise"] };
}

// Newest first: where each run stands now, plus the steps its audit trail records.
export function storyFeed(runs, records = {}, limit = 14) {
  return runs.flatMap((run) => {
    const record = records[run.run_id];
    const name = shortRepo(repoName(run));
    const status = statusLine(run, record, name);
    const events = [...(record?.audit_events || [])].reverse().map((event) => ({ at: event.at, line: narrate(event, record, name) }));
    return [status, ...events].filter((item) => item?.line && !Number.isNaN(Date.parse(item.at)))
      .map(({ at, line: [text, mark, tone = ""] }) => ({ at, text, mark, tone, run_id: run.run_id, name, full: repoName(run) }));
  }).sort((a, b) => Date.parse(b.at) - Date.parse(a.at)).slice(0, limit);
}

// The group a run opens in from the feed.
export const groupOf = (run) => GROUPS.find((item) => item.statuses?.includes(run?.status))?.id || "recent";

export function feedMarkup(items, { runs = [], loading = false } = {}) {
  if (loading) return skeleton(6, "feed");
  if (!items.length) return `<p class="ov-quiet">Nothing has happened yet</p>`;
  const clock = new Intl.DateTimeFormat("en", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  const day = new Intl.DateTimeFormat("en", { month: "short", day: "numeric" });
  const byId = new Map(runs.map((run) => [run.run_id, run]));
  let last = "";
  return `<ol class="feed">${items.map((item) => {
    const date = new Date(item.at);
    const heading = day.format(date) === last ? "" : `<li class="feed-day">${(last = day.format(date))}</li>`;
    const repo = item.text.includes(item.name) ? "" : `<span class="feed-repo">${esc(item.name)}</span>`;
    return `${heading}<li><button type="button" class="feed-item" title="${esc(item.full)}" data-open-run="${esc(item.run_id)}" data-run-group="${groupOf(byId.get(item.run_id))}"><span class="feed-icon ${item.tone}">${item.mark === "ignis" ? IGNIS : symbol(item.mark)}</span><span class="feed-text"><time datetime="${esc(item.at)}">${clock.format(date)}</time> ${esc(item.text)}${repo}</span></button></li>`;
  }).join("")}</ol>`;
}

const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[char]));
