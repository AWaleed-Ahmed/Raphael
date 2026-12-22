// Figures from GET /v1/metrics, shown as the server counts them. Nothing here is derived from
// a time series, so there is no trend: a total is a total.

const num = (value) => (Number.isFinite(Number(value)) ? Number(value) : 0);
const count = (value) => new Intl.NumberFormat("en").format(num(value));
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[char]));

const status = (metrics, ...names) => names.reduce((sum, name) => sum + num(metrics?.by_terminal_status?.[name]), 0);

export function formatDuration(seconds) {
  if (seconds == null || !Number.isFinite(Number(seconds))) return null;
  const total = Math.round(Number(seconds));
  if (total < 60) return `${total}s`;
  const minutes = Math.floor(total / 60);
  if (minutes < 60) return `${minutes}m ${String(total % 60).padStart(2, "0")}s`;
  const hours = Math.floor(minutes / 60);
  return `${hours}h ${String(minutes % 60).padStart(2, "0")}m`;
}

// What the server says about every run in the workspace.
export function summarizeMetrics(metrics) {
  if (!metrics) return null;
  const fixes = status(metrics, "success_draft_pr_ready", "success_fix_proposed");
  const escalated = status(metrics, "escalated");
  const failed = status(metrics, "failed_closed");
  const outcomes = metrics.feedback?.by_outcome || {};
  return {
    runs: num(metrics.runs_total),
    fixes,
    needsPerson: escalated + failed,
    escalated,
    failed,
    duration: formatDuration(metrics.avg_run_duration_seconds),
    patchAttempts: num(metrics.patch_attempts_total),
    verdicts: num(metrics.feedback?.events_total),
    accepted: num(outcomes.accepted),
    edited: num(outcomes.edited),
    rejected: num(outcomes.rejected),
  };
}

const sym = (name) => `<svg class="ph" viewBox="0 0 256 256" aria-hidden="true"><use href="/icons.svg#${name}"></use></svg>`;
const ZAP = `<svg class="ph" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>`;

const stat = (name, value, note, icon, tone) => `<div class="stat"><div class="stat-icon ${tone}" aria-hidden="true">${icon}</div><div class="stat-body"><dt>${esc(name)}</dt><dd>${esc(value)}</dd><span>${esc(note)}</span></div></div>`;

export function metricsStrip({ metrics = null, error = "", loading = false } = {}) {
  const summary = summarizeMetrics(metrics);
  if (!summary) {
    const text = error ? "Run figures are unavailable right now." : loading ? "Loading run figures…" : "";
    return text ? `<p class="stat-note" role="status">${text}${error ? ` <button type="button" class="link-button" data-action="reload-metrics">Try again</button>` : ""}</p>` : "";
  }
  const verdicts = summary.verdicts ? `${count(summary.accepted)} accepted · ${count(summary.edited)} edited · ${count(summary.rejected)} rejected` : "No verdicts recorded yet";
  const share = summary.runs ? `${Math.round((summary.fixes / summary.runs) * 100)}% of all runs` : "No runs yet";
  return `<dl class="stat-strip" aria-label="Workspace totals">${[
    stat("Runs", count(summary.runs), `${count(summary.patchAttempts)} patch attempts`, sym("cube"), "accent"),
    stat("Fixes ready", count(summary.fixes), share, ZAP, "accent"),
    stat("Needed a person", count(summary.needsPerson), `${count(summary.escalated)} escalated · ${count(summary.failed)} failed closed`, sym("user"), "risk"),
    stat("Average run time", summary.duration || "None yet", summary.duration ? "Start to last update" : "No finished runs", sym("clock-counter-clockwise"), "attention"),
  ].join("")}</dl><p class="stat-note">Verdicts: ${verdicts}${error ? ` · <button type="button" class="link-button" data-action="reload-metrics">Couldn’t refresh, try again</button>` : ""}</p>`;
}

const row = (name, value) => `<div class="usage-row"><dt title="${name}">${name}</dt><dd>${esc(value)}</dd></div>`;

// The profile menu's Usage rows: the same figures, as a list.
export function usageRows(metrics) {
  const summary = summarizeMetrics(metrics);
  if (!summary) return "";
  return [row("Runs", count(summary.runs)), row("Fixes ready", count(summary.fixes)), row("Needed a person", count(summary.needsPerson)), row("Average run time", summary.duration || "None yet"), row("Verdicts", count(summary.verdicts)), row("Patch attempts", count(summary.patchAttempts))].join("");
}
