// First-run onboarding: from sign-in to "Ignis is connected". Four steps, derived from
// what the console already knows (/v1/me and /v1/connectors), so nothing extra is stored
// and a finished setup never shows the wizard again.
import { roleAllows } from "./session.js";

const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[char]));
const IGNIS = `<img class="ignis-mark" src="/brands/ignis-logo-white.png" alt="" aria-hidden="true">`;
const IGNIS_REPO = "https://github.com/AWaleed-Ahmed/Ignis";

export const STEPS = [
  { id: "install", title: "Install the GitHub App" },
  { id: "repos", title: "Choose repositories" },
  { id: "connect", title: "Connect Ignis" },
  { id: "wait", title: "Wait for Ignis to check in" },
];

// Status per step: done | active | todo. `known` is false while the connector list is still
// loading or failed, so the console never shows a wizard to someone who is already set up.
export function deriveSetup({ me, tenantId, connectors = { status: "idle", items: [] }, repositories = { status: "idle", items: [] } } = {}) {
  const tenants = me?.tenants || [];
  const tenant = tenants.find((item) => item.tenant_id === tenantId) || tenants[0] || null;
  const hasTenant = Boolean(tenant);
  const ready = connectors.status === "ready";
  const items = ready ? connectors.items || [] : [];
  const live = items.filter((item) => !item.revoked_at);
  // Any connector that ever polled counts, even one revoked since: Ignis did connect.
  const polled = items.some((item) => item.last_used_at);
  const lastSeen = items.map((item) => Date.parse(item.last_used_at)).filter(Number.isFinite).sort((a, b) => b - a)[0];
  const created = hasTenant && ready && (live.length > 0 || polled);
  const status = {
    install: hasTenant ? "done" : "active",
    // GitHub's install page owns repository selection; GET /v1/installation/repositories lists what was chosen.
    repos: hasTenant ? "done" : "todo",
    connect: created ? "done" : hasTenant ? "active" : "todo",
    wait: polled ? "done" : created ? "active" : "todo",
  };
  const steps = STEPS.map((step) => ({ ...step, status: status[step.id] }));
  const known = !hasTenant || ready;
  return {
    steps,
    tenant,
    repositories,
    hasTenant,
    known,
    checking: hasTenant && !ready && connectors.status !== "error",
    connectorsFailed: hasTenant && connectors.status === "error",
    canOperate: roleAllows(tenant?.role, "operator"),
    liveCount: live.length,
    polled,
    lastSeen: Number.isFinite(lastSeen) ? new Date(lastSeen).toISOString() : null,
    complete: polled,
    // Wizard needed: no workspace yet, or no connector has ever checked in.
    needed: known && !polled,
    done: steps.filter((step) => step.status === "done").length,
    activeId: steps.find((step) => step.status === "active")?.id || null,
  };
}

// Where the user changes which repositories the App can see: the installation's own page when
// /v1/me gives its id, else the account-level list on GitHub.
export function installationSettingsUrl(tenant) {
  const id = Number.isInteger(tenant?.installation_id) ? tenant.installation_id : null;
  if (id && tenant.account_type === "Organization" && tenant.github_login) return `https://github.com/organizations/${encodeURIComponent(tenant.github_login)}/settings/installations/${id}`;
  if (id) return `https://github.com/settings/installations/${id}`;
  if (!tenant?.github_login) return "https://github.com/settings/installations";
  return tenant.account_type === "Organization"
    ? `https://github.com/organizations/${encodeURIComponent(tenant.github_login)}/settings/installations`
    : "https://github.com/settings/installations";
}

export const installUrl = (slug) => (slug ? `https://github.com/apps/${encodeURIComponent(slug)}/installations/new` : "");

const quote = (value) => (/^[\w.:/@+=-]+$/.test(value) ? value : `'${String(value).replace(/'/g, `'\\''`)}'`);

// The published chart, and the path inside a checkout of the Ignis repo for people who build it themselves.
export const HELM_CHART = "oci://ghcr.io/awaleed-ahmed/charts/ignis";
export const LOCAL_HELM_CHART = "./deploy/helm/ignis";

// The Ignis install with this workspace's values filled in. Missing values stay as <placeholders>
// so the command is never silently wrong. `local` swaps the published chart for the checkout path.
export function helmCommand({ url = "", tenantId = "", token = "", local = false } = {}) {
  const set = (key, value, hole) => `--set ${key}=${value ? quote(value) : `<${hole}>`}`;
  return [`helm upgrade --install ignis ${local ? LOCAL_HELM_CHART : HELM_CHART}`, "--namespace ignis --create-namespace", set("raphael.url", url, "raphael-url"), set("raphael.tenantId", tenantId, "tenant-id"), set("raphael.token", token, "connector-token")].join(" \\\n  ");
}

// --- Markup ------------------------------------------------------------------------

const marker = (step, index, check) => `<span class="ob-marker ${step.status}" aria-hidden="true">${step.status === "done" ? check : index + 1}</span>`;
const link = (href, text, external) => `<a class="outline-button small" href="${esc(href)}" ${external ? `target="_blank" rel="noreferrer"` : ""}>${text}${external || ""}</a>`;

function installBody(model, ctx) {
  if (model.hasTenant) return `<p>Installed on <strong>${esc(model.tenant.github_login)}</strong>.</p>`;
  const url = installUrl(ctx.appSlug);
  const action = url ? `<a class="primary-button small" href="${esc(url)}" target="_blank" rel="noreferrer">Install on GitHub ${ctx.icons.external}</a>` : `<p class="ob-note">This console has no GitHub App configured (VITE_RAPHAEL_GITHUB_APP_SLUG).</p>`;
  return `<p>Install it on your account or an organization you administer. Organization admins get the operator role; other members can view runs.</p><div class="ob-actions">${action}</div><p class="ob-note">Come back to this tab when you’re done. Raphael checks again on its own.</p>`;
}

function repoList(repositories) {
  if (repositories.status === "error") return `<p class="ob-note" role="alert">The repository list couldn’t be loaded. GitHub still has the full list.</p>`;
  if (repositories.status !== "ready") return `<p class="ob-note">Loading the repositories you selected…</p>`;
  const items = repositories.items || [];
  if (!items.length) return `<p class="ob-note">No repositories are selected yet. Pick some on GitHub and Raphael sees them here.</p>`;
  return `<ul class="ob-repos" aria-label="Selected repositories">${items.map((item) => `<li><code>${esc(item.full_name)}</code></li>`).join("")}</ul>`;
}

function reposBody(model) {
  if (!model.hasTenant) return "";
  return `<p>You picked repositories on GitHub’s install page. Raphael investigates failed deploys only in those.</p>${repoList(model.repositories)}<div class="ob-actions">${link(installationSettingsUrl(model.tenant), "Change repositories on GitHub", "")}</div>`;
}

function connectBody(model, ctx) {
  if (!model.hasTenant) return "";
  if (model.checking) return `<p class="ob-note">Checking your connectors…</p>`;
  if (model.connectorsFailed) return `<p class="ob-note" role="alert">Connectors couldn’t be loaded.</p><div class="ob-actions"><button type="button" class="outline-button small" data-setup-reload>Try again</button></div>`;
  const command = `<pre class="ob-command" tabindex="0"><code>${esc(helmCommand({ url: ctx.dispatchUrl, tenantId: model.tenant.tenant_id }))}</code></pre>`;
  const field = `<label class="ob-field">Raphael URL<input data-setup-url value="${esc(ctx.dispatchUrl)}" placeholder="https://your-raphael-core.example.com" spellcheck="false" autocomplete="off"></label>`;
  const keep = `<p class="ob-note">The model key stays in your cluster. You set it on Ignis, never in Raphael.</p><p class="ob-note">Building Ignis yourself? Run the same command from a checkout of the Ignis repo, with <code>${esc(LOCAL_HELM_CHART)}</code> in place of the chart address.</p>`;
  if (model.liveCount) return `<p>A connector token exists. Install <a href="${IGNIS_REPO}" target="_blank" rel="noreferrer">Ignis</a> in your cluster with it:</p>${command}${keep}`;
  if (!model.canOperate) return `<p>Connecting Ignis needs the operator role on <strong>${esc(model.tenant.github_login)}</strong>. Ask an operator of that workspace to connect it. You’ll see it here once they do.</p>`;
  return `<p>Create a token for your Ignis connector. It is shown once, with the install command filled in.</p>${field}<div class="ob-actions"><button type="button" class="primary-button small" data-setup-create>${IGNIS} Create connector token</button></div>${command}${keep}`;
}

function waitBody(model) {
  if (model.status !== "active") return "";
  return `<p class="ob-waiting"><span class="pulse" aria-hidden="true"></span><span role="status">Waiting for the first check-in. This takes about a minute after Ignis starts.</span></p>`;
}

const SUMMARY = {
  install: (m) => (m.hasTenant ? `Installed on ${esc(m.tenant.github_login)}` : "Raphael needs the GitHub App to see your deploys."),
  repos: (m) => (m.hasTenant ? (m.repositories?.status === "ready" ? `${m.repositories.items.length} selected on GitHub` : "Chosen on GitHub") : "You choose them on GitHub’s install page."),
  connect: (m) => (m.steps[2].status === "done" ? "Connector token created" : "Runs fixes in your own cluster."),
  wait: (m, ctx) => (m.polled ? `Connected${m.lastSeen && ctx.ago ? `, last seen ${ctx.ago(m.lastSeen)}` : ""}` : "Raphael confirms Ignis can reach it."),
};

function stepMarkup(step, index, model, ctx) {
  const body = { install: installBody, repos: reposBody, connect: connectBody, wait: waitBody }[step.id]({ ...model, status: step.status }, ctx);
  const open = step.status === "active" || (step.id === "connect" && step.status === "done" && !model.polled);
  const showBody = open || (step.id === "repos" && step.status === "done");
  return `<li class="ob-step ${step.status}" data-step="${step.id}" ${step.status === "active" ? `aria-current="step"` : ""}>${marker(step, index, ctx.icons.check)}<div class="ob-text"><h2>${step.title}</h2><p class="ob-summary">${SUMMARY[step.id](model, ctx)}</p>${showBody && body ? `<div class="ob-body">${body}</div>` : ""}</div></li>`;
}

function connectedCard(model, ctx) {
  return `<section class="ob-done" aria-labelledby="ob-done-title"><span class="ob-done-mark">${IGNIS}</span><div><h2 id="ob-done-title" tabindex="-1">Ignis is connected</h2><p>${model.lastSeen && ctx.ago ? `It last checked in ${esc(ctx.ago(model.lastSeen))}. ` : ""}When a deploy fails in a repository you selected, Raphael starts a run, has Ignis reproduce and validate a fix in your cluster, and opens a draft pull request for you to review.</p><div class="ob-actions"><a class="primary-button small" href="#overview">See your runs</a><a class="outline-button small" href="#integrations">Manage connectors</a></div></div></section>`;
}

// The wizard body. `ctx`: { appSlug, dispatchUrl, ago, icons: { check, external } }.
export function setupView(model, ctx) {
  const total = model.steps.length;
  const lede = model.complete ? "Everything is in place." : model.hasTenant ? "A few minutes from here to your first investigated deploy." : "Two quick things stand between you and your first investigated deploy.";
  return `<div class="ob-page"><div class="welcome-row"><div><h1 tabindex="-1">${model.complete ? "Setup complete" : "Get Raphael running"}</h1><p class="lede">${lede}</p></div><span class="ob-progress" aria-label="${model.done} of ${total} steps done">${model.done} of ${total}</span></div>${model.complete ? connectedCard(model, ctx) : ""}<ol class="ob-steps">${model.steps.map((step, index) => stepMarkup(step, index, model, ctx)).join("")}</ol></div>`;
}
