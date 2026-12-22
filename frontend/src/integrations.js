// Integrations: is Raphael connected to everything it needs? Ignis connectors (list,
// create with a one-time token, revoke) and the webhook sources, whose status comes
// from the loaded runs because the core has no config API.

const MAX_LABEL = 64;
const MAX_ACTIVE = 10;
const DOCS = "https://github.com/AWaleed-Ahmed/Raphael/blob/main";
const IGNIS = `<img class="ignis-mark" src="/brands/ignis-logo-white.png" alt="" aria-hidden="true">`;

const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[char]));
const symbol = (name) => `<svg class="ph" viewBox="0 0 256 256" aria-hidden="true"><use href="/icons.svg#${name}"></use></svg>`;
const day = (value) => (Number.isFinite(Date.parse(value)) ? new Intl.DateTimeFormat("en", { month: "short", day: "numeric", year: "numeric" }).format(new Date(value)) : "an unknown date");
const sentence = (message) => `${String(message || "").replace(/^\w/, (char) => char.toUpperCase()).replace(/\.$/, "")}.`;

// --- Webhook sources ---------------------------------------------------------------
// Setup facts: check_interface_auth and the webhook handlers in agent/raphael_agent/http_api,
// docs/pilot-install.md, interface/Usage.md.

// check_interface_auth(request, "producer")
const BEARER = "Authorization: Bearer token with the producer or operator role: RAPHAEL_INTERFACE_TOKENS, RAPHAEL_INTERFACE_TOKEN or a session token. With RAPHAEL_AUTH_SOURCE=db only session tokens work.";
const INGESTION_DOC = { name: "Ingestion notes", href: `${DOCS}/docs/ingestion-evidence-current-state.md` };
const defaultRepo = (from) => `The repository comes from ${from}, else RAPHAEL_DEFAULT_REPO_OWNER and RAPHAEL_DEFAULT_REPO_NAME.`;

export const SOURCES = [
  {
    id: "github", name: "GitHub", mark: "/brands/github-white.svg", path: "/v1/webhooks/github",
    kinds: (kind) => kind.startsWith("github_"),
    auth: "HMAC signature in X-Hub-Signature-256, checked against RAPHAEL_GITHUB_WEBHOOK_SECRET. Unsigned requests are only for loopback development.",
    reminder: "Point the GitHub App webhook here, subscribe the App to Installation events and set its webhook secret to the same value as RAPHAEL_GITHUB_WEBHOOK_SECRET.",
    doc: { name: "Pilot install guide", href: `${DOCS}/docs/pilot-install.md` },
  },
  {
    id: "kubernetes", name: "Kubernetes", mark: "/brands/kubernetes.svg", path: "/v1/webhooks/k8s",
    kinds: (kind) => kind.startsWith("k8s_"),
    auth: BEARER,
    setup: "Events are ignored until the core runs with RAPHAEL_K8S_WATCHER=1.",
    doc: { name: "Interface usage guide", href: `${DOCS}/interface/Usage.md` },
  },
  {
    id: "alertmanager", name: "Alertmanager", path: "/v1/webhooks/alertmanager",
    kinds: (kind) => kind === "alertmanager" || kind === "apm_alert" || kind.startsWith("prometheus"),
    auth: BEARER, setup: defaultRepo("the repo_owner and repo_name alert labels"), doc: INGESTION_DOC,
  },
  {
    id: "datadog", name: "Datadog", path: "/v1/webhooks/datadog",
    kinds: (kind) => kind.startsWith("datadog"),
    auth: BEARER, setup: defaultRepo("the repo_owner and repo_name monitor tags"), doc: INGESTION_DOC,
  },
  {
    id: "cloudwatch", name: "CloudWatch", path: "/v1/webhooks/cloudwatch",
    kinds: (kind) => kind.startsWith("cloudwatch"),
    auth: BEARER, setup: defaultRepo("the RepoOwner and RepoName alarm dimensions"), doc: INGESTION_DOC,
  },
];

// A source is connected once a loaded run was triggered by it; its last event is the newest such run.
export function sourceStatus(runs = []) {
  return SOURCES.map((source) => {
    const times = runs.filter((run) => source.kinds(String(run.trigger_kind || run.trigger?.kind || "")))
      .map((run) => Date.parse(run.trigger?.received_at || run.created_at));
    const dated = times.filter(Number.isFinite);
    return { ...source, connected: times.length > 0, lastAt: dated.length ? new Date(Math.max(...dated)).toISOString() : null };
  });
}

// The one sentence under the page title. `connectors` is the controller state.
export function headline(connectors, sources, { loading = false, unavailable = false } = {}) {
  if (loading || connectors.status === "idle" || connectors.status === "loading") return "Checking what Raphael is connected to.";
  const live = connectors.items.filter((item) => !item.revoked_at);
  const seen = live.some((item) => item.last_used_at);
  const ignis = connectors.status === "error" ? "Raphael couldn’t check on Ignis"
    : seen ? "Ignis is connected"
    : live.length ? "Ignis hasn’t checked in yet"
    : connectors.items.length ? "Ignis isn’t connected"
    : "Ignis isn’t connected yet";
  const count = sources.filter((source) => source.connected).length;
  const events = unavailable ? "source activity couldn’t be loaded"
    : count === 0 ? "no source has sent an event yet"
    : count === sources.length ? `all ${count} sources have sent events`
    : `${count} of ${sources.length} sources ${count === 1 ? "has" : "have"} sent events`;
  return `${ignis}${seen && !unavailable && count === 0 ? ", but" : " and"} ${events}.`;
}

// --- Connectors API ----------------------------------------------------------------

function apiError(message, status) {
  return Object.assign(new Error(message), { status });
}

function randomHex(bytes) {
  return Array.from(crypto.getRandomValues(new Uint8Array(bytes)), (value) => value.toString(16).padStart(2, "0")).join("");
}

// Ignis polls every 10s when busy and backs off to 60s when idle; under 2 minutes counts as Connected.
export const CONNECTED_WINDOW_MS = 2 * 60_000;

const stripVersionPrefix = (value) => String(value ?? "").trim().replace(/^contracts-/, "").replace(/^v/, "");

export function connectorStatus(item, now = Date.now()) {
  if (item.revoked_at) return { label: "Revoked", tone: "muted" };
  if (!item.last_used_at) return { label: "Not seen yet", tone: "muted" };
  if (item.contracts_compatible === false) return { label: "Incompatible", tone: "danger" };
  const seen = Date.parse(item.last_used_at);
  if (Number.isFinite(seen) && now - seen <= CONNECTED_WINDOW_MS) return { label: "Connected", tone: "success" };
  return { label: "Idle", tone: "muted" };
}

export function connectorFact(item, ago) {
  const parts = [
    item.revoked_at ? `Revoked ${day(item.revoked_at)}`
      : item.last_used_at ? `Last seen ${ago(item.last_used_at)}`
      : `Created ${day(item.created_at)}`,
  ];
  if (item.connector_version) parts.push(`Ignis v${stripVersionPrefix(item.connector_version)}`);
  if (item.contracts_version) {
    const version = stripVersionPrefix(item.contracts_version);
    if (item.contracts_compatible === true) {
      parts.push(`contracts v${version} (compatible)`);
    } else if (item.contracts_compatible === false) {
      const core = item.core_contracts_version ? stripVersionPrefix(item.core_contracts_version) : "";
      parts.push(core ? `contracts v${version} (incompatible with core v${core})` : `contracts v${version} (incompatible)`);
    } else {
      parts.push(`contracts v${version}`);
    }
  }
  return parts.join(" · ");
}

const DEMO_CONNECTORS = [
  { connector_id: "conn_demo01a2b3c4d5", label: "laptop ignis", created_at: "2026-08-12T09:14:00Z", last_used_at: "2026-08-17T07:58:00Z", revoked_at: null, connector_version: "0.1.0", contracts_version: "1.6.2", last_poll_at: "2026-08-17T07:57:00Z", contracts_compatible: true, core_contracts_version: "contracts-v1.6.2" },
  { connector_id: "conn_demo9f8e7d6c5b", label: "ci runner", created_at: "2026-08-02T16:40:00Z", last_used_at: null, revoked_at: null, connector_version: null, contracts_version: null, last_poll_at: null, contracts_compatible: null, core_contracts_version: "contracts-v1.6.2" },
  { connector_id: "conn_demo001122334a", label: "old workstation", created_at: "2026-07-20T11:05:00Z", last_used_at: "2026-07-29T18:22:00Z", revoked_at: "2026-08-01T10:00:00Z", connector_version: "0.1.0", contracts_version: "1.5.0", last_poll_at: "2026-07-29T18:21:00Z", contracts_compatible: false, core_contracts_version: "contracts-v1.6.2" },
];

// Demo mode keeps connectors in memory and mirrors the core's rules.
export function demoConnectorApi(seed = DEMO_CONNECTORS) {
  const rows = seed.map((row) => ({ ...row }));
  return {
    async list() { return { connectors: rows.map((row) => ({ ...row })) }; },
    async create(label) {
      if (label.length > MAX_LABEL) throw apiError("label must be a string of at most 64 characters", 400);
      if (rows.filter((row) => !row.revoked_at).length >= MAX_ACTIVE) throw apiError("active connector limit reached; revoke one first", 409);
      const row = { connector_id: `conn_${randomHex(8)}`, label, created_at: new Date().toISOString(), last_used_at: null, revoked_at: null, connector_version: null, contracts_version: null, last_poll_at: null, contracts_compatible: null, core_contracts_version: "contracts-v1.6.2" };
      rows.unshift(row);
      return { connector_id: row.connector_id, label, token: `rc_demo_${randomHex(24)}` };
    },
    async revoke(id) {
      const row = rows.find((item) => item.connector_id === id);
      if (!row) throw apiError("connector not found", 404);
      row.revoked_at ||= new Date().toISOString();
      return { connector_id: id, revoked: true };
    },
  };
}

function liveConnectorApi(request) {
  return {
    list: () => request("/v1/connectors"),
    create: (label) => request("/v1/connectors", { method: "POST", body: JSON.stringify({ label }) }),
    revoke: (id) => request(`/v1/connectors/${encodeURIComponent(id)}`, { method: "DELETE" }),
  };
}

// --- Page --------------------------------------------------------------------------

const nameOf = (item) => item.label || "Unlabeled connector";

// The raw token lives only in the reveal dialog's DOM: never in controller state or storage.
export function createIntegrations({ request, demo, api = demo ? demoConnectorApi() : liveConnectorApi(request), canOperate = () => true, workspace = () => "this workspace", rerender = () => {}, command = null }) {
  // `checkedAt`: when the list last came back, so a page can tell old facts from fresh ones.
  const state = { items: [], status: "idle", error: "", checkedAt: 0, showRevoked: false, open: new Set() };
  // Bumped by reset(), so a list fetched for the previous workspace is ignored.
  let generation = 0;
  let dialog = null;

  // `quiet`: a background poll that repaints only when the list changed, so a page being typed in stays put.
  async function load({ quiet = false } = {}) {
    const mine = generation;
    if (state.status !== "ready") state.status = "loading";
    try {
      const payload = await api.list();
      if (mine !== generation) return;
      const before = quiet && state.status === "ready" ? JSON.stringify(state.items) : null;
      state.items = payload.connectors || [];
      state.checkedAt = Date.now();
      if (before !== null && before === JSON.stringify(state.items)) return;
      state.status = "ready";
      state.error = "";
    } catch (error) {
      if (mine !== generation) return;
      if (quiet && state.status === "ready") return;
      state.status = "error";
      state.error = error.message || "request failed";
    }
    rerender();
  }

  function ensureLoaded() {
    if (state.status === "idle") load();
  }

  function reset() {
    generation += 1;
    dialog?.close();
    Object.assign(state, { items: [], status: "idle", error: "", checkedAt: 0, showRevoked: false });
  }

  const live = () => state.items.filter((item) => !item.revoked_at);

  function connectorRow(item, ago, now) {
    const revoked = Boolean(item.revoked_at);
    const { label: badge, tone } = connectorStatus(item, now);
    const fact = connectorFact(item, ago);
    const revoke = revoked ? "" : `<button type="button" class="int-quiet" data-connector-revoke="${esc(item.connector_id)}" aria-label="Revoke ${esc(nameOf(item))}" ${canOperate() ? "" : "disabled"}>Revoke</button>`;
    return `<li class="int-row int-connector ${revoked ? "revoked" : ""}"><span class="int-mark">${IGNIS}</span><span class="int-text"><strong title="${esc(nameOf(item))} · ${esc(item.connector_id)}">${esc(nameOf(item))}</strong><span title="${esc(fact)}">${esc(fact)}</span></span><span class="status-badge ${tone}"><span class="status-dot"></span>${badge}</span><span class="int-action">${revoke}</span></li>`;
  }

  function connectorsSection(ago, now) {
    const active = live();
    const revoked = state.items.filter((item) => item.revoked_at);
    const atLimit = active.length >= MAX_ACTIVE;
    const ready = state.status === "ready";
    const connect = (classes, text) => `<button type="button" class="${classes}" data-connector-create ${canOperate() && !atLimit ? "" : "disabled"}>${text}</button>`;
    const add = ready && active.length ? connect("outline-button small", "Add connector") : "";
    let body;
    if (state.status === "error") body = `<div class="int-empty" role="alert"><strong>Connectors couldn’t be loaded</strong><p>${esc(sentence(state.error))}</p><button type="button" class="outline-button small" data-connector-reload>Try again</button></div>`;
    else if (!ready) body = `<ul class="int-list" aria-hidden="true">${`<li class="int-row int-connector int-skeleton"></li>`.repeat(2)}</ul>`;
    else if (!active.length) body = `<div class="int-empty">${IGNIS}<strong>${revoked.length ? "No active connector" : "No connectors yet"}</strong><p>Connect Ignis so Raphael can reproduce failures in your sandbox.</p>${connect("primary-button", "Connect Ignis")}</div>`;
    else body = `<ul class="int-list">${active.map((item) => connectorRow(item, ago, now)).join("")}</ul>`;
    const history = ready && revoked.length ? `<button type="button" class="int-quiet int-history" data-connector-history aria-expanded="${state.showRevoked}">${state.showRevoked ? "Hide" : "Show"} ${revoked.length} revoked</button><ul class="int-list" data-revoked ${state.showRevoked ? "" : "hidden"}>${revoked.map((item) => connectorRow(item, ago, now)).join("")}</ul>` : "";
    const notes = [
      canOperate() ? "" : `View only. Connecting and revoking need the operator role on ${workspace()}.`,
      ready && atLimit ? `All ${MAX_ACTIVE} connector slots are in use. Revoke one to add another.` : "",
    ].filter(Boolean).map((note) => `<p class="int-note">${esc(note)}</p>`).join("");
    return `<section class="int-section" aria-labelledby="int-connectors"><header><div><h2 id="int-connectors" tabindex="-1">Connectors</h2><p>Your LLM key stays in your Ignis connector, never in Raphael.</p></div>${add}</header>${notes}${body}${history}</section>`;
  }

  function sourceRow(source, ago, { loading, unavailable }) {
    if (loading) return `<li class="int-row int-source int-skeleton" aria-hidden="true"></li>`;
    const open = state.open.has(source.id);
    const mark = source.mark ? `<img src="${source.mark}" alt="" aria-hidden="true">` : `<span aria-hidden="true">${source.name[0]}</span>`;
    const [badge, tone] = unavailable ? ["Unknown", "muted"] : source.connected ? ["Connected", "success"] : ["Not seen yet", "muted"];
    const last = !unavailable && source.lastAt ? `Last event ${ago(source.lastAt)}` : "";
    return `<li class="int-source-item ${open ? "open" : ""}"><button type="button" class="int-row int-source" data-source="${source.id}" aria-expanded="${open}" aria-controls="setup-${source.id}"><span class="int-mark">${mark}</span><span class="int-text"><strong>${source.name}</strong></span><span class="int-last">${esc(last)}</span><span class="status-badge ${tone}"><span class="status-dot"></span>${badge}</span><span class="int-chevron" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg></span></button>
      <div class="int-setup" id="setup-${source.id}" ${open ? "" : "inert"}><div><dl><div><dt>Endpoint</dt><dd><code>POST ${source.path}</code></dd></div><div><dt>Auth</dt><dd>${source.auth}</dd></div>${source.setup ? `<div><dt>Setup</dt><dd>${source.setup}</dd></div>` : ""}</dl>${source.reminder ? `<p class="int-reminder">${symbol("warning")}<span>${source.reminder}</span></p>` : ""}<a href="${source.doc.href}" target="_blank" rel="noreferrer">${source.doc.name}${symbol("arrow-up-right")}</a></div></div></li>`;
  }

  function view({ runs = [], loading = false, unavailable = false, capped = false, ago, now = Date.now() }) {
    const waiting = loading && !runs.length;
    const sources = sourceStatus(runs);
    // Said under the rows, so arriving after the runs it pushes nothing down.
    const quiet = waiting ? "" : unavailable ? "Runs couldn’t be loaded, so source activity is unknown."
      : !sources.some((source) => source.connected) ? "No events from any source yet. Open one to set it up."
      : capped ? "Based on the 100 most recent runs." : "";
    return `<div class="int-page"><div class="welcome-row"><div><h1 tabindex="-1">Integrations</h1><p class="lede int-lede" aria-live="polite">${headline(state, sources, { loading: waiting, unavailable })}</p></div></div>
      ${connectorsSection(ago, now)}
      <section class="int-section" aria-labelledby="int-sources"><header><div><h2 id="int-sources">Sources</h2></div></header><ul class="int-list int-sources">${sources.map((source) => sourceRow(source, ago, { loading: waiting, unavailable })).join("")}</ul>${quiet ? `<p class="int-note int-foot">${quiet}</p>` : ""}</section></div>`;
  }

  // --- Dialogs: native, on <body>, so a console re-render never takes the token away. ---

  function openDialog(markup, { focusBack } = {}) {
    dialog?.close();
    const node = document.createElement("dialog");
    node.className = "int-dialog";
    node.setAttribute("aria-labelledby", "int-dialog-title");
    // Locked while a request is in flight or a token is on screen: Escape must not lose it.
    let locked = false;
    node.innerHTML = markup;
    node.addEventListener("cancel", (event) => { if (locked) event.preventDefault(); });
    const handle = {
      node,
      lock(value) { locked = value; },
      show(next) { node.innerHTML = next; },
      close() {
        if (!node.isConnected) return;
        node.querySelectorAll("input").forEach((input) => { input.value = ""; input.removeAttribute("value"); });
        node.innerHTML = "";
        node.close?.();
        node.remove();
        if (dialog === handle) dialog = null;
        document.querySelector(focusBack || "[data-connector-create], [data-setup-create]")?.focus({ preventScroll: true });
      },
    };
    node.addEventListener("close", () => handle.close());
    document.body.append(node);
    dialog = handle;
    if (node.showModal) node.showModal(); else node.setAttribute("open", "");
    return handle;
  }

  const errorBox = `<p class="int-error" role="alert" data-dialog-error hidden></p>`;

  function fail(handle, error, button) {
    const box = handle.node.querySelector("[data-dialog-error]");
    if (!box) return;
    box.textContent = error.status === 403 ? "Only operators can do this on this workspace." : sentence(error.message || "request failed");
    box.hidden = false;
    button.disabled = false;
    handle.lock(false);
  }

  function openCreate() {
    if (!canOperate()) return;
    const handle = openDialog(`<form novalidate><h2 id="int-dialog-title">${IGNIS}Connect Ignis</h2><p>Name the connector after where Ignis runs.</p><label for="connector-label">Label (optional)</label><input id="connector-label" maxlength="${MAX_LABEL}" placeholder="laptop, ci runner" autocomplete="off">${errorBox}<div class="int-dialog-actions"><button type="button" class="outline-button" data-dialog-close>Cancel</button><button type="submit" class="primary-button">Create token</button></div></form>`);
    const cancel = handle.node.querySelector("[data-dialog-close]");
    const submit = handle.node.querySelector("[type=submit]");
    cancel.addEventListener("click", () => handle.close());
    handle.node.querySelector("form").addEventListener("submit", async (event) => {
      event.preventDefault();
      if (submit.disabled) return;
      submit.disabled = cancel.disabled = true;
      handle.lock(true);
      const label = handle.node.querySelector("#connector-label").value.trim();
      try {
        const result = await api.create(label);
        if (handle.node.isConnected) showToken(handle, result, label);
        load();
      } catch (error) {
        cancel.disabled = false;
        fail(handle, error, submit);
        // A conflict means the list on screen is stale.
        if (error.status === 409) load();
      }
    });
  }

  function showToken(handle, result, label) {
    handle.show(`<h2 id="int-dialog-title">Copy your token now</h2><p><strong>You won’t see this again.</strong> Raphael keeps only a hash of it.</p><label for="connector-token">Token for ${esc(label || "this connector")}</label><div class="int-token"><input id="connector-token" readonly spellcheck="false"><button type="button" class="outline-button" data-token-copy>Copy</button></div>${command ? `<label for="connector-command">Install Ignis in your cluster</label><div class="int-token int-command"><textarea id="connector-command" readonly spellcheck="false" rows="5"></textarea><button type="button" class="outline-button" data-command-copy>Copy</button></div>` : ""}<p class="int-hint">${command ? "The command has the token in it, so treat it like the token." : "Set it as <code>RAPHAEL_CONNECTOR_TOKEN</code> where your Ignis connector runs."}</p><div class="int-dialog-actions"><button type="button" class="primary-button" data-dialog-close>I’ve saved it</button></div>`);
    const input = handle.node.querySelector("#connector-token");
    // Set as a property so the token never appears in serialized markup.
    input.value = result.token;
    const copy = handle.node.querySelector("[data-token-copy]");
    copy.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(input.value); copy.textContent = "Copied"; }
      catch { input.select(); copy.textContent = "Press Ctrl+C"; }
    });
    if (command) {
      const field = handle.node.querySelector("#connector-command");
      field.value = command({ token: result.token, connectorId: result.connector_id });
      const copyCommand = handle.node.querySelector("[data-command-copy]");
      copyCommand.addEventListener("click", async () => {
        try { await navigator.clipboard.writeText(field.value); copyCommand.textContent = "Copied"; }
        catch { field.select(); copyCommand.textContent = "Press Ctrl+C"; }
      });
    }
    handle.node.querySelector("[data-dialog-close]").addEventListener("click", () => handle.close());
    copy.focus();
  }

  function openRevoke(id) {
    const item = state.items.find((entry) => entry.connector_id === id);
    if (!item || !canOperate()) return;
    const handle = openDialog(`<h2 id="int-dialog-title">Revoke ${esc(nameOf(item))}?</h2><p>Ignis can no longer connect with this token. This can’t be undone.</p><p class="int-hint"><code>${esc(item.connector_id)}</code> · created ${esc(day(item.created_at))}</p>${errorBox}<div class="int-dialog-actions"><button type="button" class="outline-button" data-dialog-close autofocus>Keep it</button><button type="button" class="outline-button int-danger" data-revoke-confirm>Revoke connector</button></div>`, { focusBack: "#int-connectors" });
    const cancel = handle.node.querySelector("[data-dialog-close]");
    const confirm = handle.node.querySelector("[data-revoke-confirm]");
    cancel.addEventListener("click", () => handle.close());
    confirm.addEventListener("click", async () => {
      confirm.disabled = true;
      handle.lock(true);
      try {
        await api.revoke(id);
        await load();
        handle.close();
      } catch (error) {
        fail(handle, error, confirm);
        if (error.status === 404) load();
      }
    });
  }

  // Toggles classes in place: a re-render would replace the row and skip its motion.
  function toggleSource(button, animate) {
    const id = button.dataset.source;
    const open = !state.open.has(id);
    if (open) state.open.add(id); else state.open.delete(id);
    const item = button.closest(".int-source-item");
    item.classList.toggle("instant", !animate);
    item.classList.toggle("open", open);
    button.setAttribute("aria-expanded", String(open));
    item.querySelector(".int-setup").toggleAttribute("inert", !open);
  }

  function bind(root) {
    root.querySelector("[data-connector-create]")?.addEventListener("click", openCreate);
    root.querySelector("[data-connector-reload]")?.addEventListener("click", () => { state.status = "idle"; load(); rerender(); });
    root.querySelectorAll("[data-connector-revoke]").forEach((button) => button.addEventListener("click", () => openRevoke(button.dataset.connectorRevoke)));
    root.querySelector("[data-connector-history]")?.addEventListener("click", (event) => {
      state.showRevoked = !state.showRevoked;
      const button = event.currentTarget;
      button.setAttribute("aria-expanded", String(state.showRevoked));
      button.textContent = `${state.showRevoked ? "Hide" : "Show"} ${state.items.filter((item) => item.revoked_at).length} revoked`;
      root.querySelector("[data-revoked]").hidden = !state.showRevoked;
    });
    root.querySelectorAll("[data-source]").forEach((button) => button.addEventListener("click", (event) => toggleSource(button, event.detail > 0)));
  }

  return { state, load, ensureLoaded, reset, view, bind, openCreate };
}
