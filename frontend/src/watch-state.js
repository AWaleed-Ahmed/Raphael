// The Overview of a live console with no runs. The core keeps no record of successful deploys,
// so this page may say that no failed deploy was caught, never that deploys are healthy.
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[char]));
const IGNIS = `<img class="ignis-mark" src="/brands/ignis-logo-white.png" alt="" aria-hidden="true">`;
const GITHUB = `<img class="watch-github" src="/brands/github-white.svg" alt="" aria-hidden="true">`;

// How long after its last check-in Ignis still counts as connected. Every poll stamps
// `last_used_at`; an idle connector polls at most 60s apart, and its docs suggest 120s to cut
// cost. Five minutes allows either one a missed poll without calling it gone.
export const RECENT_CHECK_IN_MS = 5 * 60_000;

const newest = (items) => {
  const times = items.map((item) => Date.parse(item.last_used_at)).filter(Number.isFinite);
  return times.length ? Math.max(...times) : null;
};

// What the page may claim. `model` is deriveSetup()'s result; `connectors` is the Integrations
// state, whose `checkedAt` is when the list last came back from the core.
// setup | checking | unknown | quiet | unwatched | clear
export function deriveWatch({ model, connectors, now = Date.now() }) {
  if (!model.hasTenant || model.needed) return { kind: "setup" };
  const repositories = model.repositories?.status === "ready" ? model.repositories.items.length : null;
  const facts = { repositories, lastSeen: null };
  if (model.connectorsFailed) return { ...facts, kind: "unknown" };
  if (model.checking) return { ...facts, kind: "checking" };
  const live = connectors.items.filter((item) => !item.revoked_at);
  const seen = newest(live);
  const lastSeen = seen ?? newest(connectors.items);
  const known = { ...facts, lastSeen: new Date(lastSeen).toISOString(), revoked: seen === null, replaced: seen === null && live.length > 0 };
  const recent = (at) => seen !== null && at - seen <= RECENT_CHECK_IN_MS;
  // Recent when the list was read but not any more: the list is old, so Ignis may well be fine.
  if (!recent(now)) return { ...known, kind: recent(connectors.checkedAt) ? "checking" : "quiet" };
  return { ...known, kind: repositories === 0 ? "unwatched" : "clear" };
}

const COPY = {
  clear: () => ["All clear", "No failed deploys caught so far. Raphael is watching."],
  checking: () => ["Checking on Ignis", "No failed deploys caught so far. Raphael is confirming that Ignis is still connected."],
  unknown: () => ["Couldn’t check on Ignis", "No failed deploys caught so far, but your connectors couldn’t be loaded, so Raphael can’t tell whether Ignis is connected."],
  unwatched: () => ["No repositories to watch", "The GitHub App is installed, but no repositories are selected. Pick some on GitHub so Raphael can catch failed deploys."],
  // The row beneath says when it last checked in.
  quiet: (watch) => ["Ignis has gone quiet", watch.replaced
    ? "Its connector was revoked, and the replacement hasn’t checked in yet."
    : watch.revoked ? "Its connector was revoked. Connect Ignis again so Raphael can reproduce failures and validate fixes."
    : "Raphael can’t reproduce failures or validate fixes until it checks in again."],
};

function factsMarkup(watch, seen) {
  const { kind, repositories } = watch;
  const watching = repositories === null ? "" : repositories === 0 ? "No repositories selected" : `Watching ${repositories.toLocaleString("en")} ${repositories === 1 ? "repository" : "repositories"}`;
  const [ignis, detail] = {
    checking: ["Ignis", "Checking…"],
    unknown: ["Ignis", "Unknown"],
    quiet: ["Ignis not connected", `Last checked in ${seen}`],
  }[kind] || ["Ignis connected", `Checked in ${seen}`];
  const row = (mark, name, value) => `<li><span class="watch-icon">${mark}</span><span class="watch-name">${name}</span>${value ? `<span class="watch-value">${value}</span>` : ""}</li>`;
  return row(GITHUB, "GitHub App installed", watching) + row(IGNIS, ignis, detail);
}

// `actions` is ready markup for the quiet row of buttons under the facts.
export function watchMarkup(watch, { ago, actions = "", entering = false }) {
  const seen = watch.lastSeen ? esc(ago(watch.lastSeen)) : "";
  const [title, line] = COPY[watch.kind](watch);
  return `<section class="watch ${entering ? "watch-enter" : ""}" data-watch="${watch.kind}" aria-labelledby="watch-title"><img class="watch-mark" src="/brands/raphael-white.svg" alt="" aria-hidden="true"><div class="watch-copy"><h1 id="watch-title" tabindex="-1">${title}</h1><p data-watch-text>${line}</p></div><ul class="watch-facts" data-watch-text>${factsMarkup(watch, seen)}</ul><div class="watch-actions">${actions}</div></section>`;
}
