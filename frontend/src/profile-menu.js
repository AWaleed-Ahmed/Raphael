// Profile popover: account actions, with usage figures behind Usage. It lives on <body>, so
// it survives the console re-rendering its shell underneath it.
const POPOVER_ID = "profile-menu";
const GAP = 8;

import { usageRows } from "./metrics.js";

const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[char]));
const count = (value) => new Intl.NumberFormat("en").format(Number(value) || 0);

// Demo mode only (VITE_RAPHAEL_DEMO=1): it has no /v1/metrics, so count the sample runs it shows.
export function demoMetrics(runs, records) {
  const by_terminal_status = {};
  for (const run of runs) by_terminal_status[run.status] = (by_terminal_status[run.status] || 0) + 1;
  return { runs_total: runs.length, by_terminal_status, patch_attempts_total: records.reduce((sum, record) => sum + (Number(record.attempt_count?.patch) || 0), 0) };
}

const row = (name, value) => `<div class="usage-row"><dt title="${name}">${name}</dt><dd>${value}</dd></div>`;

export function usageSection({ metrics = null, error = "" }) {
  if (!metrics) return `<p class="usage-note">${error ? "Usage is unavailable. Reopen to retry." : "Loading usage…"}</p>`;
  const stale = error ? `<p class="usage-note">Could not refresh.</p>` : "";
  return `<dl>${usageRows(metrics)}</dl>${stale}`;
}

const action = (icon, text, attributes = "", type = "button") => `<button type="${type}" class="profile-action" ${attributes}>${icon}<span>${text}</span></button>`;

// Profile, Personalization and Help have no pages yet. Log out only works with
// the proxy's session cookie, so without one it is a plain button.
// The session line appears only when the console knows when the session ends.
export function profileHeadMarkup(user) {
  const session = user.session ? `<span title="${esc(user.session)}">${esc(user.session)}</span>` : "";
  return `<div class="profile-head"><div class="user-avatar" aria-hidden="true">${esc(user.initials)}</div><div class="user-text"><strong title="${esc(user.name)}">${esc(user.name)}</strong><span title="${esc(user.role)}">${esc(user.role)}</span>${session}</div></div>`;
}

export function profileMenuMarkup({ user, signOut, icons, sample = false }) {
  const logOut = signOut ? `<form method="post" action="/auth/logout/">${action(icons.logOut, "Log out", "", "submit")}</form>` : action(icons.logOut, "Log out");
  return `${profileHeadMarkup(user)}
    <div class="profile-actions">${action(icons.profile, "Profile")}${action(icons.usage, "Usage", 'data-profile-usage aria-expanded="false" aria-controls="profile-usage"')}<div class="profile-usage" id="profile-usage" data-usage hidden></div>${action(icons.personalize, "Personalization")}${sample ? `${action(icons.settings, "Settings", 'data-profile-settings aria-expanded="false" aria-controls="profile-settings"')}<div class="profile-usage" id="profile-settings" data-settings hidden><button type="button" class="profile-sample" data-sample-run>Watch a sample run</button></div>` : ""}</div>
    <div class="profile-actions">${action(icons.help, "Help")}${logOut}</div>`;
}

// Triggers carry popovertarget, so the browser handles toggle, outside click and Escape.
export function createProfileMenu({ user, signOut, icons, usage, onOpen, onSampleRun }) {
  const menu = document.createElement("div");
  menu.id = POPOVER_ID;
  menu.className = "profile-menu";
  menu.popover = "auto";
  menu.tabIndex = -1;
  menu.setAttribute("role", "dialog");
  menu.setAttribute("aria-label", "Profile");
  menu.innerHTML = profileMenuMarkup({ user, signOut, icons, sample: Boolean(onSampleRun) });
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

  // Usage and Settings open in place under their own row.
  function reveal(name, show) {
    const toggle = menu.querySelector(`[data-profile-${name}]`);
    menu.querySelector(`#${toggle.getAttribute("aria-controls")}`).hidden = !show;
    toggle.setAttribute("aria-expanded", String(show));
    if (isOpen()) place();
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
      reveal("usage", false);
      if (onSampleRun) reveal("settings", false);
      menu.scrollTop = 0;
      menu.focus({ preventScroll: true });
      onOpen();
    } else {
      sync();
      if (focusWasInside) anchor()?.focus({ preventScroll: true });
    }
  });
  for (const name of onSampleRun ? ["usage", "settings"] : ["usage"]) {
    menu.querySelector(`[data-profile-${name}]`).addEventListener("click", (event) => reveal(name, event.currentTarget.getAttribute("aria-expanded") !== "true"));
  }
  // Cleared after hidePopover, whose beforetoggle runs first: focus then moves to the dialog.
  menu.querySelector("[data-sample-run]")?.addEventListener("click", () => { menu.hidePopover(); focusWasInside = false; onSampleRun(); });
  window.addEventListener("resize", () => { if (isOpen()) { if (anchor()?.offsetParent) place(); else menu.hidePopover(); } });
  document.addEventListener("scroll", (event) => { if (isOpen() && event.target !== menu) place(); }, true);

  // /v1/me answers after the menu exists; swap the head in place.
  function setUser(next) {
    menu.querySelector(".profile-head").outerHTML = profileHeadMarkup(next);
    if (isOpen()) place();
  }

  return { refresh, sync, setUser };
}
