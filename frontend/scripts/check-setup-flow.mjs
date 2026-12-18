// First-run onboarding walkthrough against a stub core, on the production build.
// Needs `VITE_RAPHAEL_API_URL=/api/core VITE_RAPHAEL_GITHUB_APP_SLUG=raphael-app npm run build` first
// and playwright-core with a Chrome (PLAYWRIGHT_CHROME=/path, default /usr/bin/google-chrome).
// Usage: node scripts/check-setup-flow.mjs [screenshot-dir]
import http from "node:http";
import { spawn } from "node:child_process";
import { mkdirSync } from "node:fs";
import { chromium } from "playwright-core";

const out = process.argv[2] || "setup-shots";
mkdirSync(out, { recursive: true });

// Mutable stub: the walkthrough flips these the way GitHub and Ignis would.
const world = { installed: false, role: "operator", connectors: [] };
const me = () => ({ github_login: "octo-tester", expires_at: null, tenants: world.installed ? [{ tenant_id: "t1", role: world.role, github_login: "octo-tester", account_type: "User" }] : [] });
const reply = (res, status, body) => { res.writeHead(status, { "content-type": "application/json" }); res.end(JSON.stringify(body)); };
const core = http.createServer((req, res) => {
  const path = new URL(req.url, "http://x").pathname.replace(/\/$/, "");
  const chunks = [];
  req.on("data", (chunk) => chunks.push(chunk));
  req.on("end", () => {
    if (path === "/__world") { Object.assign(world, JSON.parse(Buffer.concat(chunks) || "{}")); return reply(res, 200, world); }
    if (path === "/__heartbeat") { world.connectors.forEach((item) => { item.last_used_at ||= new Date().toISOString(); }); return reply(res, 200, {}); }
    if (path === "/v1/me") return reply(res, 200, me());
    if (path === "/v1/runs") return reply(res, 200, { runs: [] });
    if (path === "/v1/metrics") return reply(res, 200, { runs_total: 0, patch_attempts_total: 0, publish_modes: {} });
    if (path === "/v1/connectors" && req.method === "GET") return reply(res, 200, { connectors: world.connectors });
    if (path === "/v1/connectors" && req.method === "POST") {
      if (world.role !== "operator") return reply(res, 403, { error: { message: "operator role required" } });
      const row = { connector_id: `conn_${world.connectors.length + 1}a2b3c4d5`, label: JSON.parse(Buffer.concat(chunks) || "{}").label || "", created_at: new Date().toISOString(), last_used_at: null, revoked_at: null };
      world.connectors.unshift(row);
      return reply(res, 200, { connector_id: row.connector_id, label: row.label, token: "rc_live_3f9a1c07d2b84e65a0c1f7d9e8b24a63" });
    }
    reply(res, 404, { error: { message: "not found" } });
  });
}).listen(8098, "127.0.0.1");
const set = (patch) => fetch("http://127.0.0.1:8098/__world", { method: "POST", body: JSON.stringify(patch) });

const next = spawn("npx", ["next", "start", "-p", "3113"], { env: { ...process.env, RAPHAEL_CORE_URL: "http://127.0.0.1:8098" }, stdio: "ignore", detached: true });
await new Promise((resolve) => setTimeout(resolve, 6000));

const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROME || "/usr/bin/google-chrome" });
let failed = false;
const check = (name, ok) => { console.log(`${ok ? "ok  " : "FAIL"} ${name}`); failed ||= !ok; };
const open = async () => {
  const context = await browser.newContext({ viewport: { width: 1360, height: 860 } });
  await context.addCookies([{ name: "raphael_session", value: "test", url: "http://localhost:3113" }]);
  await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: "http://localhost:3113" }).catch(() => {});
  const page = await context.newPage();
  await page.goto("http://localhost:3113/console/");
  return { context, page };
};
const shot = (page, name) => page.screenshot({ path: `${out}/${name}.png` });
const step = (page, id) => page.locator(`[data-step="${id}"]`);

try {
  // 1. Signed in, no GitHub App installation yet.
  let { context, page } = await open();
  await page.getByRole("heading", { name: "Get Raphael running" }).waitFor();
  check("step 1 is current with an install link", (await step(page, "install").getAttribute("aria-current")) === "step" && (await page.locator('a[href="https://github.com/apps/raphael-app/installations/new"]').count()) === 1);
  check("steps 3 and 4 are not offered yet", (await page.locator("[data-setup-create]").count()) === 0);
  await shot(page, "1-install-the-github-app");

  // 2. Install on GitHub, come back to the tab.
  await set({ installed: true });
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await page.locator("[data-setup-create]").waitFor({ timeout: 8000 });
  check("returning focus re-reads /v1/me and moves to step 3", (await step(page, "connect").getAttribute("aria-current")) === "step" && /Installed on octo-tester/.test(await step(page, "install").innerText()));
  check("repositories step links to the installation settings", (await page.locator('a[href="https://github.com/settings/installations"]').count()) === 1);
  await shot(page, "2-repositories-and-connect");

  // 3. Create the token; it and the install command appear once.
  await page.fill("[data-setup-url]", "https://raphael-core.example.com");
  await page.locator("[data-setup-create]").click();
  await page.locator("#connector-label").fill("prod cluster");
  await page.getByRole("button", { name: "Create token" }).click();
  await page.locator("#connector-command").waitFor();
  const command = await page.locator("#connector-command").inputValue();
  check("helm command is pre-filled with URL, tenant and token", command.includes("--set raphael.url=https://raphael-core.example.com") && command.includes("--set raphael.tenantId=t1") && command.includes("--set raphael.token=rc_live_3f9a1c07d2b84e65a0c1f7d9e8b24a63"));
  await shot(page, "3-token-and-helm-command");
  await page.getByRole("button", { name: "I’ve saved it" }).click();
  check("the token is gone from the page after closing", !(await page.content()).includes("rc_live_3f9a1c07"));

  // 4. Waiting for the first heartbeat, then connected.
  await step(page, "wait").getByText("Waiting for the first check-in").waitFor();
  await shot(page, "4-waiting-for-the-first-check-in");
  await fetch("http://127.0.0.1:8098/__heartbeat");
  await page.getByRole("heading", { name: "Ignis is connected" }).waitFor({ timeout: 10000 });
  check("polling shows Ignis is connected", /failed deploy|deploy fails/.test(await page.locator(".ob-done").innerText()));
  await shot(page, "5-ignis-is-connected");
  await context.close();

  // 5. A returning user with a working connector never sees the wizard.
  ({ context, page } = await open());
  await page.getByRole("heading", { name: "No runs yet" }).waitFor();
  await page.waitForTimeout(1500);
  check("returning user is not sent to setup", !/#setup/.test(page.url()) && (await page.getByText("Finish setup").count()) === 0);
  await shot(page, "6-returning-user-overview");
  await context.close();

  // 6. A reader sees who to ask instead of the create button.
  await set({ connectors: [], role: "reader" });
  ({ context, page } = await open());
  await page.getByText("Ask an operator").waitFor({ timeout: 8000 });
  check("reader has no create button", (await page.locator("[data-setup-create]").count()) === 0);
  await shot(page, "7-reader-sees-who-to-ask");
  await context.close();
} catch (error) {
  console.log(`FAIL ${error.message}`);
  failed = true;
}
await browser.close();
core.close();
process.kill(-next.pid); // the whole group: npx leaves next-server running otherwise
process.exit(failed ? 1 : 0);
