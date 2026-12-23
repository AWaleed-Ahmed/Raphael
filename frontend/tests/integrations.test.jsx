import assert from "node:assert/strict";
import { test } from "node:test";
import { JSDOM } from "jsdom";
import {
  connectorFact,
  connectorStatus,
  createIntegrations,
  demoConnectorApi,
  headline,
  sourceStatus,
} from "../src/integrations.js";
import { RECENT_CHECK_IN_MS } from "../src/watch-state.js";

const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "http://localhost:3000" });
Object.assign(globalThis, { window: dom.window, document: dom.window.document, localStorage: dom.window.localStorage });

const flush = async () => { for (let i = 0; i < 5; i += 1) await new Promise((resolve) => setTimeout(resolve, 0)); };
const ago = () => "2h ago";
const row = (over = {}) => ({ connector_id: "conn_1", label: "one", created_at: "2026-08-01T00:00:00Z", last_used_at: null, revoked_at: null, ...over });

async function mount(options = {}, viewOptions = {}) {
  document.body.innerHTML = `<main></main>`;
  const main = document.querySelector("main");
  let page;
  const render = () => { main.innerHTML = page.view({ ago, ...viewOptions }); page.bind(main); };
  page = createIntegrations({ demo: true, rerender: render, ...options });
  await page.load();
  return { page, main, dialog: () => document.querySelector(".int-dialog") };
}

const submit = (node) => node.querySelector("form").dispatchEvent(new dom.window.Event("submit", { cancelable: true }));

test("source status and last event come from the runs' trigger kind", () => {
  const status = Object.fromEntries(sourceStatus([
    { trigger_kind: "github_check_run", created_at: "2026-08-17T07:00:00Z" },
    { trigger_kind: "github_workflow_run", created_at: "2026-08-17T08:00:00Z" },
    { trigger: { kind: "datadog", received_at: "2026-08-16T01:00:00Z" } },
    { trigger_kind: "prometheus_alert", created_at: "2026-08-15T00:00:00Z" },
    { trigger_kind: "manual_ui", created_at: "2026-08-17T09:00:00Z" },
  ]).map((source) => [source.id, [source.connected, source.lastAt]]));
  assert.deepEqual(status, {
    github: [true, "2026-08-17T08:00:00.000Z"],
    kubernetes: [false, null],
    alertmanager: [true, "2026-08-15T00:00:00.000Z"],
    datadog: [true, "2026-08-16T01:00:00.000Z"],
    cloudwatch: [false, null],
  });
});

test("the headline counts only what is known", () => {
  const sources = sourceStatus([{ trigger_kind: "k8s_workload" }, { trigger_kind: "cloudwatch" }]);
  const ready = (items) => ({ status: "ready", items });
  assert.equal(headline(ready([row({ last_used_at: "2026-08-17T00:00:00Z" })]), sources), "Ignis is connected and 2 of 5 sources have sent events.");
  assert.equal(headline(ready([row({ last_used_at: "2026-08-17T00:00:00Z" })]), sourceStatus([])), "Ignis is connected, but no source has sent an event yet.");
  assert.equal(headline(ready([row()]), sources.slice(2)), "Ignis hasn’t checked in yet and 1 of 3 sources has sent events.");
  assert.equal(headline(ready([row({ revoked_at: "2026-08-02T00:00:00Z" })]), sourceStatus([])), "Ignis isn’t connected and no source has sent an event yet.");
  assert.match(headline(ready([]), sources, { unavailable: true }), /source activity couldn’t be loaded/);
  assert.match(headline({ status: "loading", items: [] }, sources), /^Checking/);
});

test("the token is shown once and dropped when the dialog closes", async () => {
  const { page, main, dialog } = await mount();
  main.querySelector("[data-connector-create]").click();
  dialog().querySelector("#connector-label").value = "build box";
  submit(dialog());
  await flush();

  const token = dialog().querySelector("#connector-token").value;
  assert.match(token, /^rc_demo_/);
  assert.match(dialog().textContent, /won’t see this again/);
  assert.ok(!document.documentElement.outerHTML.includes(token), "token only in the input's value");
  const escape = new dom.window.Event("cancel", { cancelable: true });
  dialog().dispatchEvent(escape);
  assert.ok(escape.defaultPrevented, "Escape does not throw the token away");

  const input = dialog().querySelector("#connector-token");
  dialog().querySelector("[data-dialog-close]").click();
  assert.equal(dialog(), null);
  assert.equal(input.value, "", "input emptied");
  assert.ok(!JSON.stringify(page.state).includes(token), "token kept in state");
  assert.equal(localStorage.length, 0);
  assert.match(main.textContent, /build box/);
});

test("readers see connectors but cannot create or revoke", async () => {
  const { main, dialog } = await mount({ canOperate: () => false, workspace: () => "acme" });
  assert.equal(main.querySelector("[data-connector-create]").disabled, true);
  assert.ok([...main.querySelectorAll("[data-connector-revoke]")].every((button) => button.disabled));
  assert.match(main.textContent, /View only\..*operator role on acme/);
  main.querySelector("[data-connector-create]").dispatchEvent(new dom.window.Event("click"));
  assert.equal(dialog(), null);
});

test("empty and revoked-only lists offer Connect Ignis, with revoked ones folded away", async () => {
  const empty = await mount({ api: demoConnectorApi([]) });
  assert.match(empty.main.textContent, /No connectors yet/);
  assert.equal(empty.main.querySelector("[data-connector-create]").textContent, "Connect Ignis");
  assert.match(empty.main.textContent, /No events from any source yet/);
  const revoked = await mount({ api: demoConnectorApi([row({ revoked_at: "2026-08-02T00:00:00Z" })]) });
  assert.equal(revoked.main.querySelector("[data-connector-create]").textContent, "Connect Ignis");
  assert.equal(revoked.main.querySelector("[data-revoked]").hidden, true);
  revoked.main.querySelector("[data-connector-history]").click();
  assert.equal(revoked.main.querySelector("[data-revoked]").hidden, false);
});

test("ten active connectors disable adding, and a 409 is explained in the dialog", async () => {
  const full = await mount({ api: demoConnectorApi(Array.from({ length: 10 }, (_, i) => row({ connector_id: `conn_${i}` }))) });
  assert.equal(full.main.querySelector("[data-connector-create]").disabled, true);
  assert.match(full.main.textContent, /All 10 connector slots are in use/);

  const api = { list: async () => ({ connectors: [] }), create: async () => { throw Object.assign(new Error("active connector limit reached; revoke one first"), { status: 409 }); } };
  const { main, dialog } = await mount({ api });
  main.querySelector("[data-connector-create]").click();
  submit(dialog());
  await flush();
  const error = dialog().querySelector("[data-dialog-error]");
  assert.equal(error.hidden, false);
  assert.equal(error.textContent, "Active connector limit reached; revoke one first.");
});

test("revoke asks before calling DELETE", async () => {
  const calls = [];
  const rows = [row()];
  const request = async (path, options = {}) => {
    calls.push(`${options.method || "GET"} ${path}`);
    if (options.method === "DELETE") rows[0].revoked_at = "2026-08-02T00:00:00Z";
    return { connectors: rows.map((item) => ({ ...item })) };
  };
  const { main, dialog } = await mount({ demo: false, request });
  main.querySelector("[data-connector-revoke]").click();
  assert.match(dialog().textContent, /Revoke one\?/);
  assert.ok(!calls.some((call) => call.startsWith("DELETE")));
  dialog().querySelector("[data-revoke-confirm]").click();
  await flush();
  assert.ok(calls.includes("DELETE /v1/connectors/conn_1"));
  assert.equal(dialog(), null);
  assert.equal(main.querySelector("[data-connector-revoke]"), null);
});

test("a list fetched before a workspace switch is ignored", async () => {
  let release;
  const api = { list: () => new Promise((resolve) => { release = resolve; }) };
  const page = createIntegrations({ api });
  const pending = page.load();
  page.reset();
  release({ connectors: [row()] });
  await pending;
  assert.deepEqual(page.state.items, []);
  assert.equal(page.state.status, "idle");
});

test("sources expand in place and the GitHub row carries the App reminder", async () => {
  const { page, main } = await mount({}, { runs: [{ trigger_kind: "github_check_run", created_at: "2026-08-17T07:00:00Z" }] });
  const button = main.querySelector('[data-source="github"]');
  assert.match(button.textContent, /Last event 2h ago.*Connected/);
  button.click();
  assert.equal(button.getAttribute("aria-expanded"), "true");
  assert.ok(page.state.open.has("github"));
  assert.match(main.querySelector("#setup-github").textContent, /Installation events/);
  assert.match(main.querySelector('[data-source="kubernetes"]').textContent, /Not seen yet/);
  assert.equal(main.querySelector("input"), null, "the page never asks for a provider key");
});

test("connectors show version, contract compatibility and a Connected badge for as long as the Overview calls Ignis connected", async () => {
  const now = Date.parse("2026-12-22T20:00:00Z");
  const recent = new Date(now - RECENT_CHECK_IN_MS + 1_000).toISOString();
  const stale = new Date(now - RECENT_CHECK_IN_MS - 1_000).toISOString();

  assert.deepEqual(connectorStatus(row({ last_used_at: recent, contracts_compatible: true }), now), { label: "Connected", tone: "success" });
  assert.deepEqual(connectorStatus(row({ last_used_at: stale, contracts_compatible: true }), now), { label: "Not seen recently", tone: "muted" });
  assert.deepEqual(connectorStatus(row({ last_used_at: recent, contracts_compatible: false }), now), { label: "Incompatible", tone: "danger" });
  assert.deepEqual(connectorStatus(row({ last_used_at: null }), now), { label: "Not seen yet", tone: "muted" });
  assert.deepEqual(connectorStatus(row({ last_used_at: recent, revoked_at: recent }), now), { label: "Revoked", tone: "muted" });

  assert.equal(
    connectorFact(row({ last_used_at: recent, connector_version: "0.1.0", contracts_version: "1.6.2", contracts_compatible: true, core_contracts_version: "contracts-v1.6.2" }), () => "30s ago"),
    "Last seen 30s ago · Ignis v0.1.0 · contracts v1.6.2 (compatible)",
  );
  assert.equal(
    connectorFact(row({ last_used_at: recent, connector_version: "0.0.9", contracts_version: "1.5.0", contracts_compatible: false, core_contracts_version: "contracts-v1.6.2" }), () => "30s ago"),
    "Last seen 30s ago · Ignis v0.0.9 · contracts v1.5.0 (incompatible with core v1.6.2)",
  );

  const items = [
    row({ connector_id: "conn_ok", label: "prod sandbox", last_used_at: recent, connector_version: "0.1.0", contracts_version: "1.6.2", contracts_compatible: true, core_contracts_version: "contracts-v1.6.2" }),
    row({ connector_id: "conn_bad", label: "old sandbox", last_used_at: recent, connector_version: "0.0.9", contracts_version: "1.5.0", contracts_compatible: false, core_contracts_version: "contracts-v1.6.2" }),
    row({ connector_id: "conn_idle", label: "quiet sandbox", last_used_at: stale, connector_version: "0.1.0", contracts_version: "1.6.2", contracts_compatible: true, core_contracts_version: "contracts-v1.6.2" }),
  ];
  const { main } = await mount({ api: demoConnectorApi(items) }, { now });
  const rows = [...main.querySelectorAll(".int-connector")];
  assert.match(rows[0].textContent, /prod sandbox.*Ignis v0\.1\.0.*contracts v1\.6\.2 \(compatible\).*Connected/);
  assert.match(rows[1].textContent, /old sandbox.*Ignis v0\.0\.9.*contracts v1\.5\.0 \(incompatible with core v1\.6\.2\).*Incompatible/);
  assert.ok(rows[1].querySelector(".status-badge.danger"));
  assert.match(rows[2].textContent, /quiet sandbox.*Not seen recently/);
});
