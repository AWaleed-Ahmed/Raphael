// Recent runs: the server filters GET /v1/runs understands, the search the console does over
// loaded rows, and paging with next_cursor. Pure, so tests can import it.

export const PAGE_SIZE = 50;

export const STATUS_OPTIONS = [
  ["", "Any status"],
  ["pending", "Waiting to start"],
  ["running", "Running"],
  ["success_draft_pr_ready", "Draft PR ready"],
  ["success_fix_proposed", "Fix proposed"],
  ["escalated", "Escalated"],
  ["failed_closed", "Failed closed"],
  ["cancelled", "Cancelled"],
];

// "owner/name" filters both; a bare "name" filters the repository name only.
export function parseRepoFilter(value) {
  const parts = String(value || "").trim().replace(/^\/+|\/+$/g, "").split("/");
  if (parts.length >= 2 && parts[0] && parts[1]) return { owner: parts[0], repo: parts[1] };
  return parts[0] ? { repo: parts[0] } : {};
}

// `q` is the free-text search the server runs over every run (id, repository, status, failure class,
// terminal reason, pull request), not just the rows already loaded.
export function runsQuery({ repo = "", status = "", q = "" } = {}, cursor = null, limit = PAGE_SIZE) {
  const params = new URLSearchParams({ limit: String(limit) });
  for (const [key, value] of Object.entries(parseRepoFilter(repo))) params.set(key, value);
  if (status) params.set("status", status);
  if (String(q || "").trim()) params.set("q", String(q).trim());
  if (cursor) params.set("cursor", cursor);
  return `/v1/runs?${params}`;
}

export const filtersActive = (filters = {}) => Boolean(String(filters.repo || "").trim() || filters.status || String(filters.q || "").trim());

// Append a page without repeating a run a refresh already returned.
export function appendRuns(current, page) {
  const seen = new Set(current.map((run) => run.run_id));
  return [...current, ...page.filter((run) => !seen.has(run.run_id))];
}

// Demo mode's search over the rows it has: id, repository, failure class and status. Live consoles ask the server (`q`).
export function searchRuns(runs, query) {
  const needle = String(query || "").trim().toLowerCase();
  if (!needle) return runs;
  return runs.filter((run) => `${run.run_id} ${run.repository?.owner}/${run.repository?.name} ${run.failure_class || ""} ${run.status || ""}`.toLowerCase().includes(needle));
}

// Demo mode has no server: apply the same filters to the sample rows.
export function matchesFilters(run, filters = {}) {
  const { owner, repo } = parseRepoFilter(filters.repo);
  if (owner && run.repository?.owner !== owner) return false;
  if (repo && run.repository?.name !== repo) return false;
  if (filters.status && run.status !== filters.status) return false;
  return !String(filters.q || "").trim() || searchRuns([run], filters.q).length > 0;
}

// The line under the list: what is shown, out of how many the server counts when it can say.
export function footerNote({ shown, total = null, filtered = false, hasMore = false, searching = false }) {
  if (searching) return `${shown} match${shown === 1 ? "" : "es"} among the ${hasMore ? "runs loaded so far" : "runs listed"}`;
  if (!filtered && Number.isFinite(total) && total >= shown) return `Showing ${shown} of ${total} runs`;
  return `Showing ${shown} run${shown === 1 ? "" : "s"}${hasMore ? ", more available" : ""}`;
}
