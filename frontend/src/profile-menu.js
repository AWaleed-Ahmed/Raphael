// Profile popover: usage figures, Settings and Sign out. It lives on <body>, so
// it survives the console re-rendering its shell underneath it.
const POPOVER_ID = "profile-menu";
const GAP = 8;

const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[char]));
const count = (value) => new Intl.NumberFormat("en").format(Number(value) || 0);

// Demo mode has no /v1/metrics, so count the sample runs the console is showing.
export function demoMetrics(runs, records) {
  return { runs_total: runs.length, patch_attempts_total: records.reduce((sum, record) => sum + (Number(record.attempt_count?.patch) || 0), 0) };
}

const row = (name, value) => `<div class="usage-row"><dt title="${name}">${name}</dt><dd>${value}</dd></div>`;

export function usageSection({ demo = false, metrics = null, error = "" }) {
  const head = `<div class="usage-head"><h3>Usage</h3>${demo ? `<span class="demo-chip" title="Demo values">Demo</span>` : ""}</div>`;
  if (!metrics) return `${head}<p class="usage-note">${error ? "Usage is unavailable. Reopen to retry." : "Loading usage…"}</p>`;
  const stale = error ? `<p class="usage-note">Could not refresh.</p>` : "";
  return `${head}<dl>${row("Runs", count(metrics.runs_total))}${row("Patch attempts", count(metrics.patch_attempts_total))}</dl>${stale}`;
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
      style.width = "";
      menu.classList.remove("over-row");
      style.top = `${Math.max(GAP, rect.bottom + GAP)}px`;
      style.right = `${Math.max(GAP, width - rect.right)}px`;
      style.maxHeight = `${height - Math.max(GAP, rect.bottom + GAP) - GAP}px`;
      style.transformOrigin = "top right";
      return;
    }
    // Sidebar trigger: above the row, or beside the avatar when it is a rail.
    const rail = Boolean(trigger.closest(".nav-collapsed"));
    // On the open sidebar it is exactly as wide as the user row, so it never crosses the panel edge.
    style.width = rail ? "" : `${rect.width}px`;
    menu.classList.toggle("over-row", !rail);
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
