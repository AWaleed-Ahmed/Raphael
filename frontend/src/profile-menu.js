// Profile popover: usage figures, Settings and Sign out. It lives on <body>, so
// it survives the console re-rendering its shell underneath it.
const POPOVER_ID = "profile-menu";
const GAP = 8;

const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[char]));
const sentence = (value) => { const text = String(value).replaceAll("_", " "); return text.charAt(0).toUpperCase() + text.slice(1); };
// Statuses are worded exactly as the run badges word them.
const titled = (value) => String(value).replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
const count = (value) => new Intl.NumberFormat("en").format(Number(value) || 0);
const money = (value) => new Intl.NumberFormat("en", { style: "currency", currency: "USD", maximumFractionDigits: value > 0 && value < 0.01 ? 4 : 2 }).format(value);

// Sums token_and_cost_usage over full run records. A run can be cached once per
// version, so the last record for each run id wins.
export function sumUsage(records) {
  const byRun = new Map();
  for (const record of records) if (record?.token_and_cost_usage) byRun.set(record.run_id, record.token_and_cost_usage);
  const total = { runs: byRun.size, tokens: 0, cost: 0 };
  for (const usage of byRun.values()) {
    total.tokens += Number(usage.model_tokens) || 0;
    total.cost += Number(usage.estimated_cost_usd) || 0;
  }
  return total;
}

// Demo mode has no /v1/metrics, so count the sample runs the console is showing.
export function demoMetrics(runs, records) {
  const metrics = { runs_total: runs.length, patch_attempts_total: 0, by_terminal_status: {}, publish_modes: {} };
  for (const run of runs) metrics.by_terminal_status[run.status] = (metrics.by_terminal_status[run.status] || 0) + 1;
  for (const record of records) {
    metrics.patch_attempts_total += Number(record.attempt_count?.patch) || 0;
    const mode = record.publish?.mode;
    if (mode) metrics.publish_modes[mode] = (metrics.publish_modes[mode] || 0) + 1;
  }
  return metrics;
}

const row = (name, value) => `<div class="usage-row"><dt title="${esc(name)}">${esc(name)}</dt><dd>${esc(value)}</dd></div>`;

function group(title, counts, label) {
  const entries = Object.entries(counts || {}).sort((a, b) => b[1] - a[1]);
  if (!entries.length) return "";
  return `<h4>${title}</h4><dl>${entries.map(([name, value]) => row(label(name), count(value))).join("")}</dl>`;
}

export function usageSection({ demo = false, metrics = null, error = "", records = [] }) {
  const head = `<div class="usage-head"><h3>Usage</h3>${demo ? `<span class="demo-chip">Demo values</span>` : ""}</div>`;
  if (!metrics) {
    return `${head}<p class="usage-note">${error ? `Usage is unavailable: ${esc(error)}. Reopen this menu to retry.` : "Loading usage…"}</p>`;
  }
  const spent = sumUsage(records);
  const spend = spent.runs
    ? `<h4>Model spend, ${count(spent.runs)} ${demo ? "sample" : "opened"} run${spent.runs === 1 ? "" : "s"}</h4><dl>${row("Tokens", count(spent.tokens))}${row("Estimated cost", money(spent.cost))}</dl>`
    : `<p class="usage-note">Open a run to total its tokens and cost.</p>`;
  const stale = error ? `<p class="usage-note">Could not refresh: ${esc(error)}.</p>` : "";
  return `${head}<dl class="usage-totals">${row("Runs", count(metrics.runs_total))}${row("Patch attempts", count(metrics.patch_attempts_total))}</dl>${group("Runs by status", metrics.by_terminal_status, titled)}${group("Runs by publish mode", metrics.publish_modes, sentence)}${spend}${stale}`;
}

export function profileMenuMarkup({ user, signOut, icons }) {
  return `<div class="profile-head"><div class="user-avatar" aria-hidden="true">${esc(user.initials)}</div><div class="user-text"><strong title="${esc(user.name)}">${esc(user.name)}</strong><span title="${esc(user.role)}">${esc(user.role)}</span></div></div>
    <div class="profile-usage" data-usage></div>
    <div class="profile-actions"><button type="button" class="profile-action" data-profile-settings>${icons.settings}<span>Settings</span></button>${signOut ? `<form method="post" action="/auth/logout/"><button type="submit" class="profile-action">${icons.signOut}<span>Sign out</span></button></form>` : ""}</div>`;
}

// Triggers carry popovertarget, so the browser handles toggle, outside click and Escape.
export function createProfileMenu({ user, signOut, icons, usage, onOpen, onSettings }) {
  const menu = document.createElement("div");
  menu.id = POPOVER_ID;
  menu.className = "profile-menu";
  menu.popover = "auto";
  menu.tabIndex = -1;
  menu.setAttribute("role", "dialog");
  menu.setAttribute("aria-label", "Profile");
  menu.innerHTML = profileMenuMarkup({ user, signOut, icons });
  document.body.append(menu);

  let anchorId = "";
  let focusWasInside = false;
  const isOpen = () => menu.matches(":popover-open");
  const anchor = () => document.getElementById(anchorId);
  const triggers = () => document.querySelectorAll(`[popovertarget="${POPOVER_ID}"]`);

  function place() {
    const trigger = anchor();
    if (!trigger?.offsetParent) return;
    const rect = trigger.getBoundingClientRect();
    const { clientWidth: width } = document.documentElement;
    const height = window.innerHeight;
    const style = menu.style;
    style.top = style.right = style.bottom = style.left = "auto";
    if (trigger.dataset.placement === "below") {
      style.top = `${Math.max(GAP, rect.bottom + GAP)}px`;
      style.right = `${Math.max(GAP, width - rect.right)}px`;
      style.maxHeight = `${height - Math.max(GAP, rect.bottom + GAP) - GAP}px`;
      style.transformOrigin = "top right";
      return;
    }
    // Sidebar trigger: above the row, or beside the avatar when it is a rail.
    const rail = Boolean(trigger.closest(".nav-collapsed"));
    const bottom = Math.max(GAP, rail ? height - rect.bottom : height - rect.top + GAP);
    style.left = `${rail ? rect.right + GAP + 6 : rect.left}px`;
    style.bottom = `${bottom}px`;
    style.maxHeight = `${height - bottom - GAP}px`;
    style.transformOrigin = "bottom left";
  }

  function refresh() {
    if (!isOpen()) return;
    menu.querySelector("[data-usage]").innerHTML = usageSection(usage());
    place();
  }

  // The shell was rebuilt: point the new trigger buttons at the current state.
  function sync() {
    for (const trigger of triggers()) trigger.setAttribute("aria-expanded", String(isOpen() && trigger.id === anchorId));
    refresh();
  }

  document.addEventListener("click", (event) => {
    const trigger = event.target.closest?.(`[popovertarget="${POPOVER_ID}"]`);
    if (trigger) anchorId = trigger.id;
  }, true);
  menu.addEventListener("beforetoggle", (event) => {
    if (event.newState === "closed") focusWasInside = menu.contains(document.activeElement);
  });
  menu.addEventListener("toggle", (event) => {
    if (event.newState === "open") {
      sync();
      menu.scrollTop = 0;
      menu.focus({ preventScroll: true });
      onOpen();
    } else {
      sync();
      if (focusWasInside) anchor()?.focus({ preventScroll: true });
    }
  });
  // Cleared after hidePopover, whose beforetoggle runs first: focus then stays on Settings.
  menu.querySelector("[data-profile-settings]").addEventListener("click", () => { menu.hidePopover(); focusWasInside = false; onSettings(); });
  window.addEventListener("resize", () => { if (isOpen()) { if (anchor()?.offsetParent) place(); else menu.hidePopover(); } });
  document.addEventListener("scroll", (event) => { if (isOpen() && event.target !== menu) place(); }, true);

  return { refresh, sync };
}
