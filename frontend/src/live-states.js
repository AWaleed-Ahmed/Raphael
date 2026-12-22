// What live mode shows instead of runs when there are none to show: an honest error with a
// retry, or an empty state that says how to get the first run. Never sample data.
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[char]));
const IGNIS = `<img class="ignis-mark" src="/brands/ignis-logo-white.png" alt="" aria-hidden="true">`;

export function loadErrorCard({ message = "", refreshIcon = "" } = {}) {
  return `<section class="install-card live-state" role="alert"><h1>Couldn’t load your runs</h1><p class="lede">Raphael core didn’t answer, so there is nothing real to show yet. No sample data is substituted.</p>${message ? `<p class="live-state-detail">${esc(message)}</p>` : ""}<div class="install-actions"><button type="button" class="primary-button" data-action="refresh">${refreshIcon} Try again</button></div></section>`;
}

// Zero runs in live mode: point at the two things a first run needs, and say which are done.
export function noRunsCard({ appSlug = "", externalIcon = "", connectHref = "#integrations", ignisConnected = false, appInstalled = false } = {}) {
  const install = appSlug && !appInstalled ? `<a class="outline-button" href="https://github.com/apps/${encodeURIComponent(appSlug)}/installations/new" target="_blank" rel="noreferrer">Install the GitHub App ${externalIcon}</a>` : "";
  const connect = ignisConnected ? "" : `<a class="primary-button" href="${connectHref}">${IGNIS} Connect Ignis</a>`;
  const ignisStep = ignisConnected
    ? `${IGNIS} Ignis is connected and will reproduce and validate fixes in your own sandbox.`
    : `${IGNIS} Connect your Ignis connector, so fixes are reproduced and validated in your own sandbox.`;
  const appStep = appInstalled
    ? "The GitHub App is installed on the repositories Raphael watches."
    : "Install the GitHub App on the repositories Raphael should watch.";
  const ready = ignisConnected && appInstalled;
  const lede = ready
    ? "Everything is set up. Runs appear here after a deploy fails on a repository Raphael can see."
    : "Raphael is connected and watching. Runs appear here after a deploy fails on a repository it can see.";
  const actions = connect || install ? `<div class="install-actions">${connect}${install}</div>` : "";
  return `<section class="install-card live-state"><h1>No runs yet</h1><p class="lede">${lede}</p><ol class="install-steps"><li>${ignisStep}</li><li>${appStep}</li></ol>${actions}</section>`;
}

// Zero runs in live mode: compact inline banner so the dashboard stays visible underneath.
export function noRunsBanner({ appSlug = "", externalIcon = "", connectHref = "#integrations", ignisConnected = false, appInstalled = false } = {}) {
  const install = appSlug && !appInstalled ? `<a class="outline-button small" href="https://github.com/apps/${encodeURIComponent(appSlug)}/installations/new" target="_blank" rel="noreferrer">Install GitHub App ${externalIcon}</a>` : "";
  const connect = ignisConnected ? "" : `<a class="primary-button small" href="${connectHref}">${IGNIS} Connect Ignis</a>`;
  const message = ignisConnected && appInstalled
    ? "Everything is set up. Runs appear here after a deploy fails on a repository Raphael can see."
    : ignisConnected
      ? "Install the GitHub App on the repositories Raphael should watch."
      : appInstalled
        ? "Connect Ignis so Raphael can reproduce and validate fixes in your sandbox."
        : "Connect Ignis and install the GitHub App so Raphael can investigate failed deploys.";
  const actions = connect || install ? `<div class="install-actions">${connect}${install}</div>` : "";
  return `<section class="empty-run-banner live-state" aria-label="Getting started"><div class="empty-run-banner-copy"><strong>No runs yet</strong><span>${message}</span></div>${actions}</section>`;
}

// A refresh failed after runs had loaded: keep the real runs, say they may be stale.
export function staleNote(message = "") {
  return `<p class="live-state-note" role="status">Couldn’t refresh${message ? `: ${esc(message)}` : ""}. These runs may be out of date. <button type="button" class="link-button" data-action="refresh">Try again</button></p>`;
}
