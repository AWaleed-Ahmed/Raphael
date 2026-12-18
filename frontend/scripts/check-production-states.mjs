// Production-build check: no demo data, an honest error with no core, a real empty state with
// a stub core that has no runs. Needs `VITE_RAPHAEL_API_URL=/api/core npm run build` first
// and playwright-core with a Chrome (PLAYWRIGHT_CHROME=/path, default /usr/bin/google-chrome).
// Usage: node scripts/check-production-states.mjs [screenshot-dir]
import http from "node:http";
import { spawn } from "node:child_process";
import { mkdirSync } from "node:fs";
import { chromium } from "playwright-core";

const out = process.argv[2] || "check-shots";
mkdirSync(out, { recursive: true });
const me = { github_login: "octo-tester", expires_at: null, tenants: [{ tenant_id: "t1", role: "operator", github_login: "octo-tester", account_type: "User" }] };
const routes = { "/v1/me": me, "/v1/runs": { runs: [] }, "/v1/metrics": { runs_total: 0, patch_attempts_total: 0, publish_modes: {} }, "/v1/connectors": { connectors: [] } };
const core = http.createServer((req, res) => {
  const body = routes[new URL(req.url, "http://x").pathname.replace(/\/$/, "")];
  res.writeHead(body ? 200 : 404, { "content-type": "application/json" });
  res.end(JSON.stringify(body || { error: { message: "not found" } }));
}).listen(8099, "127.0.0.1");

const serve = (port, env) => spawn("npx", ["next", "start", "-p", String(port)], { env: { ...process.env, ...env }, stdio: "ignore" });
const servers = [serve(3111, { RAPHAEL_CORE_URL: "" }), serve(3112, { RAPHAEL_CORE_URL: "http://127.0.0.1:8099" })];
await new Promise((resolve) => setTimeout(resolve, 6000));

const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROME || "/usr/bin/google-chrome" });
let failed = false;
for (const [port, tag, expect, forbid] of [
  [3111, "no-core-error", /Couldn’t load your runs[\s\S]*Try again/, /Agent connected/],
  [3112, "stub-core-empty", /No runs yet[\s\S]*Connect Ignis/, /Couldn’t load/],
]) {
  const context = await browser.newContext({ viewport: { width: 1360, height: 860 } });
  await context.addCookies([{ name: "raphael_session", value: "test", url: `http://localhost:${port}` }]);
  const page = await context.newPage();
  await page.goto(`http://localhost:${port}/console/`);
  await page.waitForTimeout(2500);
  const text = await page.locator("main").innerText();
  const demo = /run-kgroot|acme-platform|demo-user|Watch a sample run/i.test(text);
  const ok = expect.test(text) && !forbid.test(text) && !demo;
  console.log(`${ok ? "ok  " : "FAIL"} ${tag}`);
  failed ||= !ok;
  await page.screenshot({ path: `${out}/${tag}.png` });
  await context.close();
}
await browser.close();
core.close();
for (const server of servers) server.kill();
process.exit(failed ? 1 : 0);
