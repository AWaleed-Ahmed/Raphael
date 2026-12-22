// The dot on the browser tab's icon: something happened to a run while this tab was in the
// background. It goes as soon as the tab is looked at.
import { IN_FLIGHT } from "./run-actions.js";

const ICON = "/favicon.svg?v=2";
const BADGED = "/favicon-badge.svg?v=1";

// Worth a dot: a run that started since `before`, or one that was in flight and has ended.
// Steps inside a run are not, and neither is an old run that merely moved onto the page.
export function runsNews(before, after) {
  const known = new Map(before.map((run) => [run.run_id, run.status]));
  const newest = Math.max(0, ...before.map((run) => Date.parse(run.created_at) || 0));
  return after.some((run) => (known.has(run.run_id)
    ? IN_FLIGHT.has(known.get(run.run_id)) && !IN_FLIGHT.has(run.status)
    : Date.parse(run.created_at) >= newest));
}

export function setTabBadge(on, doc = document) {
  const link = doc.querySelector('link[rel="icon"]');
  const href = on ? BADGED : ICON;
  if (link && link.getAttribute("href") !== href) link.setAttribute("href", href);
}
