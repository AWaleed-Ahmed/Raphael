import assert from "node:assert/strict";
import { test } from "node:test";
import { JSDOM } from "jsdom";
import { createIntegrations, demoConnectorApi } from "../src/integrations.js";
import { deriveSetup, helmCommand, installationSettingsUrl, installUrl, setupView } from "../src/onboarding.js";

const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "http://localhost:3000" });
Object.assign(globalThis, { window: dom.window, document: dom.window.document, localStorage: dom.window.localStorage });

const tenant = (role = "operator", over = {}) => ({ tenant_id: "t1", role, github_login: "octo", account_type: "User", ...over });
const me = (...tenants) => ({ github_login: "octo", tenants });
const conn = (over = {}) => ({ connector_id: "conn_1", label: "x", created_at: "2026-08-01T00:00:00Z", last_used_at: null, revoked_at: null, ...over });
const ready = (...items) => ({ status: "ready", items });
const statuses = (model) => Object.fromEntries(model.steps.map((step) => [step.id, step.status]));

test("no tenant: install is the active step and nothing after it is reachable", () => {
  const model = deriveSetup({ me: me(), tenantId: "", connectors: { status: "idle", items: [] } });
  assert.deepEqual(statuses(model), { install: "active", repos: "todo", connect: "todo", wait: "todo" });
  assert.equal(model.needed, true);
  assert.equal(model.known, true);
  assert.equal(model.activeId, "install");
});

test("tenant without a connector: connect is active, once the list has loaded", () => {
  const model = deriveSetup({ me: me(tenant()), tenantId: "t1", connectors: ready() });
  assert.deepEqual(statuses(model), { install: "done", repos: "done", connect: "active", wait: "todo" });
  assert.equal(model.needed, true);
  assert.equal(model.done, 2);
});

test("while connectors load the wizard is not asserted, so a returning user never sees it flash", () => {
  for (const status of ["idle", "loading", "error"]) {
    const model = deriveSetup({ me: me(tenant()), tenantId: "t1", connectors: { status, items: [conn({ last_used_at: "2026-08-02T00:00:00Z" })] } });
    assert.equal(model.known, false, status);
    assert.equal(model.needed, false, status);
  }
  assert.equal(deriveSetup({ me: me(tenant()), tenantId: "t1", connectors: { status: "loading", items: [] } }).checking, true);
  assert.equal(deriveSetup({ me: me(tenant()), tenantId: "t1", connectors: { status: "error", items: [] } }).connectorsFailed, true);
});

test("a connector that never polled leaves the last step waiting", () => {
  const model = deriveSetup({ me: me(tenant()), tenantId: "t1", connectors: ready(conn()) });
  assert.deepEqual(statuses(model), { install: "done", repos: "done", connect: "done", wait: "active" });
  assert.equal(model.activeId, "wait");
  assert.equal(model.needed, true);
});

test("a revoked connector that never polled does not count as created", () => {
  const model = deriveSetup({ me: me(tenant()), tenantId: "t1", connectors: ready(conn({ revoked_at: "2026-08-02T00:00:00Z" })) });
  assert.equal(statuses(model).connect, "active");
});

test("connected: any connector that ever polled finishes setup, even one revoked since", () => {
  for (const items of [[conn({ last_used_at: "2026-08-02T10:00:00Z" })], [conn({ last_used_at: "2026-08-02T10:00:00Z", revoked_at: "2026-08-03T00:00:00Z" })]]) {
    const model = deriveSetup({ me: me(tenant()), tenantId: "t1", connectors: ready(...items) });
    assert.deepEqual(statuses(model), { install: "done", repos: "done", connect: "done", wait: "done" });
    assert.equal(model.complete, true);
    assert.equal(model.needed, false);
    assert.equal(model.activeId, null);
    assert.equal(model.lastSeen, "2026-08-02T10:00:00.000Z");
  }
});

test("role gating: only operators can create the token, readers are told who to ask", () => {
  const operator = deriveSetup({ me: me(tenant("operator")), tenantId: "t1", connectors: ready() });
  const reader = deriveSetup({ me: me(tenant("reader")), tenantId: "t1", connectors: ready() });
  const producer = deriveSetup({ me: me(tenant("producer")), tenantId: "t1", connectors: ready() });
  assert.deepEqual([operator.canOperate, reader.canOperate, producer.canOperate], [true, false, false]);
  const ctx = { appSlug: "raphael", dispatchUrl: "https://core.example.com", icons: { check: "", external: "" } };
  assert.match(setupView(operator, ctx), /data-setup-create/);
  const readerPage = setupView(reader, ctx);
  assert.doesNotMatch(readerPage, /data-setup-create/);
  assert.match(readerPage, /needs the operator role on <strong>octo<\/strong>\. Ask an operator/);
});

test("the tenant in use decides the role, not the first one listed", () => {
  const model = deriveSetup({ me: me(tenant("operator"), tenant("reader", { tenant_id: "t2", github_login: "acme" })), tenantId: "t2", connectors: ready() });
  assert.equal(model.canOperate, false);
  assert.equal(model.tenant.github_login, "acme");
});

test("the helm command carries the values, quotes odd ones and keeps holes visible", () => {
  assert.equal(helmCommand({ url: "https://core.example.com", tenantId: "t1", token: "rc_abc123" }), "helm upgrade --install ignis oci://ghcr.io/awaleed-ahmed/charts/ignis \\\n  --namespace ignis --create-namespace \\\n  --set raphael.url=https://core.example.com \\\n  --set raphael.tenantId=t1 \\\n  --set raphael.token=rc_abc123");
  const empty = helmCommand({});
  assert.match(empty, /raphael\.url=<raphael-url>/);
  assert.match(empty, /raphael\.tenantId=<tenant-id>/);
  assert.match(empty, /raphael\.token=<connector-token>/);
  assert.match(helmCommand({ url: "https://x/y?a=1&b=2" }), /raphael\.url='https:\/\/x\/y\?a=1&b=2'/);
  // Self-builders keep the checkout path.
  assert.match(helmCommand({ local: true }), /^helm upgrade --install ignis \.\/deploy\/helm\/ignis /);
});

test("the installation link goes to the installation's own page when /v1/me gives its id", () => {
  assert.equal(installationSettingsUrl(tenant("operator", { installation_id: 555 })), "https://github.com/settings/installations/555");
  assert.equal(installationSettingsUrl(tenant("operator", { installation_id: 7, account_type: "Organization", github_login: "acme" })), "https://github.com/organizations/acme/settings/installations/7");
  assert.equal(installationSettingsUrl(tenant("operator", { installation_id: null })), "https://github.com/settings/installations");
});

test("the repositories step lists the selected repositories read-only, with their states", () => {
  const ctx = { appSlug: "raphael-app", dispatchUrl: "", icons: { check: "", external: "" } };
  const page = (repositories) => setupView(deriveSetup({ me: me(tenant("operator", { installation_id: 555 })), tenantId: "t1", connectors: ready(conn()), repositories }), ctx);
  const listed = page({ status: "ready", items: [{ full_name: "acme/api" }, { full_name: "acme/<web>" }] });
  assert.match(listed, /<code>acme\/api<\/code>/);
  assert.match(listed, /<code>acme\/&lt;web&gt;<\/code>/);
  assert.match(listed, /2 selected on GitHub/);
  assert.match(listed, /href="https:\/\/github\.com\/settings\/installations\/555"/);
  assert.doesNotMatch(listed, /<input[^>]*repo/i);
  assert.match(page({ status: "ready", items: [] }), /No repositories are selected yet/);
  assert.match(page({ status: "loading", items: [] }), /Loading the repositories/);
  assert.match(page({ status: "error", items: [] }), /couldn’t be loaded/);
});

test("the connect step shows the published chart and a note for self-builders", () => {
  const page = setupView(deriveSetup({ me: me(tenant()), tenantId: "t1", connectors: ready() }), { appSlug: "x", dispatchUrl: "https://core.example.com", icons: { check: "", external: "" } });
  assert.match(page, /oci:\/\/ghcr\.io\/awaleed-ahmed\/charts\/ignis/);
  assert.match(page, /Building Ignis yourself\?[^]*\.\/deploy\/helm\/ignis/);
});

test("install and installation settings links", () => {
  assert.equal(installUrl("raphael-app"), "https://github.com/apps/raphael-app/installations/new");
  assert.equal(installUrl(""), "");
  assert.equal(installationSettingsUrl(tenant()), "https://github.com/settings/installations");
  assert.equal(installationSettingsUrl(tenant("operator", { account_type: "Organization", github_login: "acme corp" })), "https://github.com/organizations/acme%20corp/settings/installations");
});

test("the wizard text never claims a repository list it does not have", () => {
  const ctx = { appSlug: "raphael-app", dispatchUrl: "", icons: { check: "", external: "" } };
  const before = setupView(deriveSetup({ me: me(), tenantId: "", connectors: { status: "idle", items: [] } }), ctx);
  assert.match(before, /github\.com\/apps\/raphael-app\/installations\/new/);
  const after = setupView(deriveSetup({ me: me(tenant()), tenantId: "t1", connectors: ready(conn()) }), ctx);
  assert.match(after, /Change repositories/);
  assert.match(after, /Waiting for the first check-in/);
  assert.match(setupView(deriveSetup({ me: me(tenant()), tenantId: "t1", connectors: ready(conn({ last_used_at: "2026-08-02T00:00:00Z" })) }), ctx), /Ignis is connected/);
});

test("the token dialog shows the install command with the token, and drops both on close", async () => {
  document.body.innerHTML = "";
  const page = createIntegrations({ demo: true, api: demoConnectorApi([]), command: ({ token }) => helmCommand({ url: "https://core.example.com", tenantId: "t1", token }) });
  page.openCreate();
  const dialog = () => document.querySelector(".int-dialog");
  dialog().querySelector("form").dispatchEvent(new dom.window.Event("submit", { cancelable: true }));
  for (let i = 0; i < 5; i += 1) await new Promise((resolve) => setTimeout(resolve, 0));
  const token = dialog().querySelector("#connector-token").value;
  assert.match(token, /^rc_demo_/);
  const command = dialog().querySelector("#connector-command").value;
  assert.ok(command.includes(`--set raphael.token=${token}`));
  assert.ok(command.includes("--set raphael.tenantId=t1"));
  assert.ok(!dialog().innerHTML.includes(token), "token is a property, never serialized markup");
  dialog().querySelector("[data-dialog-close]").click();
  assert.equal(dialog(), null);
});
