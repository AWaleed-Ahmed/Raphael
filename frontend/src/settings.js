// Settings page: account, workspace, publishing, safety checks, webhook bearer, data deletion
// and sign out. Markup and helpers are pure; main.js loads the data and binds the events.

const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[char]));

// GET /v1/pilot/go-nogo checks in plain language. `pass` says what holds, `fail` what to fix.
const CHECKS = {
  partner_mode_set: ["Delivery mode is recognised", "Raphael knows how it is allowed to deliver fixes.", "The delivery mode is unset or unknown. Set RAPHAEL_PARTNER_MODE to dry_run, allowlist or diagnosis_only."],
  default_safe_partner: ["Delivery is safe by default", "Fixes stay dry runs unless live publishing was deliberately narrowed.", "Live publishing is on without a short allowlist. Narrow it before relying on it."],
  empty_allowlist_blocks_live: ["No allowlist means no live publishing", "With no failure classes allowlisted, Raphael can only dry run.", "The allowlist guard did not hold. Treat live publishing as unsafe."],
  no_auto_merge_configured: ["Nothing merges automatically", "Raphael opens draft pull requests and never merges them.", "Auto-merge is switched on. Raphael does not support it. Unset RAPHAEL_AUTO_MERGE."],
  llm_default_off_for_pilot: ["Core-side model diagnosis is off", "Diagnosis does not call a model from the core. Your model key stays with Ignis.", "Core-side model diagnosis is on. Turn RAPHAEL_LLM_DIAGNOSIS off for the pilot."],
  local_models_off_or_shadow: ["Experimental models cannot act", "Local models are off, or run in shadow without changing results.", "Experimental models are active. Turn them off or into shadow mode."],
  live_token_present: ["A GitHub token is available for draft PRs", "Live mode can open draft pull requests.", "Live mode has no GitHub token, so publishing will fail closed. Add RAPHAEL_GITHUB_TOKEN."],
  live_allowlist_narrow: ["The live allowlist is narrow", "Live publishing covers three failure classes or fewer.", "More than three failure classes may publish live. Narrow RAPHAEL_LIVE_PUBLISH_FAILURE_CLASSES."],
};

export function plainCheck(check) {
  const [title, pass, fail] = CHECKS[check?.id] || [String(check?.id || "Check").replaceAll("_", " "), "This check passed.", check?.detail || "This check failed."];
  return { title, note: check?.ok ? pass : fail, ok: Boolean(check?.ok) };
}

// The live_* checks exist only when partner=allowlist, publish=live and the allowlist is not empty:
// the one posture in which fixes are published for real. Anything else is a dry run.
export function publishModeFromVerdict(verdict) {
  if (!Array.isArray(verdict?.checks)) return null;
  return verdict.checks.some((check) => check.id === "live_allowlist_narrow") ? "live" : "dry_run";
}

export function verdictSummary(verdict) {
  if (!verdict) return null;
  const checks = verdict.checks || [];
  const failed = checks.filter((check) => !check.ok).length;
  return { go: Boolean(verdict.go), total: checks.length, failed, headline: verdict.go ? "All safety checks pass" : failed === 1 ? `1 of ${checks.length} safety checks needs attention` : `${failed} of ${checks.length} safety checks need attention` };
}

// request() throws errors with status and payload. The core answers 409 with the verdict for NO-GO.
export async function fetchSafety(request) {
  try {
    return { status: "ready", verdict: await request("/v1/pilot/go-nogo") };
  } catch (error) {
    if (error.status === 409 && Array.isArray(error.payload?.checks)) return { status: "ready", verdict: error.payload };
    if (error.status === 403 || error.code === "forbidden") return { status: "forbidden" };
    return { status: "error", message: error.message || "The safety checks could not be loaded" };
  }
}

export async function fetchWebhookToken(request) {
  try {
    const payload = await request("/v1/webhook-token");
    return { status: "ready", token: String(payload.token || "") };
  } catch (error) {
    if (error.status === 503 || error.code === "unavailable") return { status: "unavailable", message: "Webhook tokens are not configured on this core." };
    if (error.status === 403 || error.code === "forbidden") return { status: "forbidden" };
    return { status: "error", message: error.message || "The token could not be loaded" };
  }
}

// Type-to-confirm: the exact tenant id, nothing else.
export const deleteReady = (typed, tenantId) => Boolean(tenantId) && String(typed ?? "").trim() === tenantId;

export function deleteSummary(result) {
  const counts = result?.counts && typeof result.counts === "object" ? Object.entries(result.counts).filter(([, value]) => Number(value) > 0) : [];
  return counts.length ? counts.map(([name, value]) => `${value} ${name.replaceAll("_", " ")}`).join(", ") : "No records were left to delete";
}

const section = (id, title, lede, body) => `<section class="set-card" aria-labelledby="set-${id}"><header><h2 id="set-${id}">${title}</h2>${lede ? `<p>${lede}</p>` : ""}</header>${body}</section>`;
const fact = (name, value) => `<div><dt>${esc(name)}</dt><dd>${value}</dd></div>`;

function accountCard({ me, tenant, session }) {
  return section("account", "Your account", "Who you are signed in as, and what you can do in this workspace.", `<dl class="set-facts">${[
    fact("GitHub account", esc(me?.github_login || "Unknown")),
    fact("Role here", tenant?.role ? `${esc(tenant.role.replace(/^\w/, (c) => c.toUpperCase()))}${tenant.role === "operator" ? " · can act on runs and change settings" : tenant.role === "producer" ? " · can start runs" : " · view only"}` : "No workspace"),
    session ? fact("Session", esc(session)) : "",
  ].join("")}</dl>`);
}

function workspaceCard({ tenants, tenantId }) {
  const rows = tenants || [];
  const picker = rows.length > 1
    ? `<label class="set-field">Workspace<select data-tenant-select-settings>${rows.map((item) => `<option value="${esc(item.tenant_id)}" ${item.tenant_id === tenantId ? "selected" : ""}>${esc(item.github_login)} · ${esc(item.account_type === "User" ? "Personal" : "Organization")} · ${esc(item.role)}</option>`).join("")}</select></label>`
    : "";
  const current = rows.find((item) => item.tenant_id === tenantId);
  return section("workspace", "Workspace", rows.length > 1 ? "Everything below applies to the workspace you pick." : "Everything below applies to this workspace.", `${picker}<dl class="set-facts">${[fact("Name", esc(current?.github_login || "None")), fact("Workspace ID", `<code>${esc(tenantId || "none")}</code>`)].join("")}</dl>`);
}

// /v1/me carries the deployment's publish mode for every role; the go/no-go verdict (operators only) is the fallback.
export const publishModeFromMe = (me) => (me?.publish_mode === "live" || me?.publish_mode === "dry_run" ? me.publish_mode : null);

function publishingCard({ safety, operator, me }) {
  const mode = publishModeFromMe(me) || (operator ? publishModeFromVerdict(safety?.verdict) : null);
  if (!mode && !operator) return section("publishing", "Publishing", "Whether fixes become real pull requests.", `<p class="set-quiet">Only operators can see the publishing mode.</p>`);
  if (!mode) return section("publishing", "Publishing", "Whether fixes become real pull requests.", `<p class="set-quiet">${safety?.status === "error" ? "The publishing mode is unavailable right now." : "Checking the publishing mode…"}</p>`);
  const live = mode === "live";
  return section("publishing", "Publishing", "Whether fixes become real pull requests.", `<div class="set-mode ${live ? "live" : "dry"}"><strong>${live ? "Live: allowlisted fixes open draft pull requests" : "Dry run: nothing is posted to GitHub"}</strong><p>${live ? "Only the failure classes on the allowlist publish. Raphael never merges." : "Raphael investigates and validates fixes, then keeps them in the run for you to copy. No branch, pull request or comment is created."}</p></div>${live ? "" : `<details class="set-how"><summary>How to turn publishing on</summary><ol><li>This is a setting on your Raphael core, not a switch in this console.</li><li>Set RAPHAEL_PARTNER_MODE=allowlist, RAPHAEL_PUBLISH_MODE=live and RAPHAEL_LIVE_PUBLISH_FAILURE_CLASSES to the classes you trust, plus a GitHub token.</li><li>Redeploy the core. This page then shows Live, and Retry on a run opens its draft pull request.</li></ol></details>`}`);
}

function safetyCard({ safety, operator, demo }) {
  const body = (content) => section("safety", "Safety checks", "Read from the core’s current configuration, in plain language.", content);
  if (!operator) return body(`<p class="set-quiet">Only operators can read the go/no-go checks. Ask an operator of this workspace.</p>`);
  if (safety?.status === "forbidden") return body(`<p class="set-quiet">Your role can’t read the go/no-go checks. They need the operator role.</p>`);
  if (safety?.status === "error") return body(`<p class="set-quiet" role="alert">${esc(safety.message)}</p><button type="button" class="outline-button small" data-settings-reload="safety">Try again</button>`);
  const summary = verdictSummary(safety?.verdict);
  if (!summary) return body(`<p class="set-quiet" role="status">Loading the checks…</p>`);
  const ordered = [...safety.verdict.checks].sort((a, b) => Number(a.ok) - Number(b.ok)).map(plainCheck);
  return body(`<div class="set-verdict ${summary.go ? "go" : "nogo"}"><span>${summary.go ? "Go" : "No-go"}</span><strong>${esc(summary.headline)}</strong></div>${demo ? `<p class="set-quiet">Sample posture for the demo.</p>` : ""}<ul class="set-checks">${ordered.map((check) => `<li class="${check.ok ? "ok" : "failed"}"><span class="set-mark" role="img" aria-label="${check.ok ? "Passed" : "Needs attention"}">${check.ok ? "✓" : "!"}</span><div><strong>${esc(check.title)}</strong><p>${esc(check.note)}</p></div></li>`).join("")}</ul>`);
}

function webhookCard({ token, operator }) {
  const body = (content) => section("webhook", "Webhook bearer", "For Kubernetes events and APM alerts (Alertmanager, Datadog, CloudWatch). GitHub uses the GitHub App instead.", content);
  if (!operator) return body(`<p class="set-quiet">Only operators can reveal the webhook bearer.</p>`);
  if (token?.status === "unavailable" || token?.status === "forbidden") return body(`<p class="set-quiet">${esc(token.message || "Your role can’t reveal the bearer. It needs the operator role.")}</p>`);
  if (token?.status === "ready" && token.shown) return body(`<div class="set-secret"><code data-secret aria-label="Webhook bearer token">${esc(token.token)}</code><div class="set-row"><button type="button" class="outline-button small" data-settings-copy-token>Copy</button><button type="button" class="outline-button small" data-settings-hide-token>Hide</button></div></div><p class="set-quiet">Send it as <code>Authorization: Bearer …</code> to <code>/v1/webhooks/k8s</code>, <code>/alertmanager</code>, <code>/datadog</code> or <code>/cloudwatch</code> on your core. Treat it like a password.</p>`);
  return body(`<div class="set-secret"><code aria-hidden="true">••••••••••••••••••••</code><div class="set-row"><button type="button" class="outline-button small" data-settings-reveal-token ${token?.status === "loading" ? "disabled" : ""}>${token?.status === "loading" ? "Revealing…" : "Reveal"}</button></div></div>${token?.status === "error" ? `<p class="set-error" role="alert">${esc(token.message)}</p>` : ""}`);
}

function dangerCard({ tenantId, tenant, operator, deleting }) {
  const body = (content) => section("delete", "Delete this workspace’s data", "Erases every run, piece of evidence, verdict and connector for this workspace, and ends its sessions. It does not touch your GitHub repositories.", content);
  if (!operator) return body(`<p class="set-quiet">Only operators can delete a workspace’s data.</p>`);
  const state = deleting || {};
  return body(`<form class="set-delete" data-settings-delete><label class="set-field"><span>Type <code>${esc(tenantId)}</code> to confirm${tenant?.github_login ? ` (${esc(tenant.github_login)})` : ""}</span><input type="text" autocomplete="off" spellcheck="false" data-delete-confirm value="${esc(state.typed || "")}" ${state.busy ? "disabled" : ""}></label><button type="submit" class="outline-button danger" data-delete-submit ${deleteReady(state.typed, tenantId) && !state.busy ? "" : "disabled"}>${state.busy ? "Deleting…" : "Delete this workspace’s data"}</button></form>${state.error ? `<p class="set-error" role="alert">${esc(state.error)}</p>` : ""}<p class="set-quiet">This can’t be undone. You are signed out afterwards.</p>`);
}

function signOutCard({ proxied }) {
  const control = proxied ? `<form method="post" action="/auth/logout/"><button type="submit" class="outline-button">Sign out</button></form>` : `<p class="set-quiet">This console connects with a token you set up, so there is no session to end.</p>`;
  return section("signout", "Sign out", "Ends this browser’s session. Your workspace and its runs stay as they are.", control);
}

export function settingsView(context) {
  const { operator, demo } = context;
  return `<div class="view-head"><div><h1 tabindex="-1">Settings</h1><p class="lede">Your account, how Raphael delivers fixes, and the controls around your data.</p></div></div><div class="set-grid">${accountCard(context)}${workspaceCard(context)}${publishingCard(context)}${safetyCard({ ...context, operator, demo })}${webhookCard(context)}${dangerCard(context)}${signOutCard(context)}</div>`;
}

// Demo posture for VITE_RAPHAEL_DEMO builds: dry run with one failing check so every state shows.
export const demoVerdict = {
  go: false,
  checks: [
    { id: "partner_mode_set", ok: true, detail: "RAPHAEL_PARTNER_MODE=dry_run" },
    { id: "default_safe_partner", ok: true, detail: "partner dry_run (safe default)" },
    { id: "empty_allowlist_blocks_live", ok: true, detail: "allowlist empty" },
    { id: "no_auto_merge_configured", ok: true, detail: "unset" },
    { id: "llm_default_off_for_pilot", ok: false, detail: "RAPHAEL_LLM_DIAGNOSIS=1" },
  ],
  failed: ["llm_default_off_for_pilot"],
  recommendation: "NO-GO",
};
