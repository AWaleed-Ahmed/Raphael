// Production-build pass over run actions, Settings, metrics and Recent-run filters against a
// stub core. Needs `VITE_RAPHAEL_API_URL=/api/core npm run build` first and playwright-core
// with a Chrome (PLAYWRIGHT_CORE=path-to-playwright-core, PLAYWRIGHT_CHROME=/path).
// Usage: node scripts/check-console-pieces.mjs [screenshot-dir]
import http from "node:http";
import { spawn } from "node:child_process";
import { mkdirSync } from "node:fs";

const { chromium } = await import(process.env.PLAYWRIGHT_CORE || "playwright-core");
const out = process.argv[2] || "pieces-shots";
mkdirSync(out, { recursive: true });

const NOW = Date.now();
const iso = (minutesAgo) => new Date(NOW - minutesAgo * 60000).toISOString();
const row = (run_id, status, owner, name, minutesAgo, extra = {}) => ({ run_id, status, repository: { owner, name }, commit_sha: "a5d9c13b2e4f8a77c1", created_at: iso(minutesAgo + 6), updated_at: iso(minutesAgo), failure_class: "probe_misconfiguration", trigger_kind: "github_check_run", ...extra });
const featured = [
  row("run-live-1", "running", "northstar", "checkout", 3),
  row("run-dry-1", "success_fix_proposed", "northstar", "inventory", 20, { failure_class: "invalid_missing_config" }),
  row("run-pr-1", "success_draft_pr_ready", "acme-platform", "payments", 45, { pull_request_url: "https://github.com/acme-platform/payments/pull/9" }),
  row("run-limited", "failed_closed", "acme-platform", "limiter", 60, { terminal_reason: "validation_failed" }),
  row("run-gated", "escalated", "acme-platform", "gated", 70, { terminal_reason: "human_requested" }),
  row("run-conflict", "cancelled", "acme-platform", "conflicted", 80),
];
const filler = Array.from({ length: 124 }, (_, i) => row(`run-old-${String(i).padStart(3, "0")}`, i % 3 ? "escalated" : "failed_closed", "acme-platform", `service-${i % 9}`, 100 + i));
const runs = [...featured, ...filler];
const diff = "@@ -40,7 +40,7 @@ spec:\n-              path: /ready\n+              path: /healthz\n";
const records = {
  "run-live-1": { ...featured[0], current_node: "validate", audit_events: [] },
  "run-dry-1": { ...featured[1], current_node: "publish_or_escalate", sandbox_mode: "live", active_patch_id: "patch-1", candidate_patches: [{ patch_id: "patch-1", attempt: 1, files: [{ path: "deploy/inventory-worker.yaml", action: "modify", unified_diff_hunk: diff }], rationale: { summary: "Point the worker at the rotated secret key." }, policy_status: "allowed", policy_violations: [] }], validation_results: [{ passed: true, full_validation: true, checks: [{ name: "repeatability", kind: "health_http", status: "passed", mandatory: true, message: "3/3 repeat runs passed." }] }], publish: { ok: true, mode: "dry_run", delivery: "draft_pr", dry_run: true, message: "Dry-run draft PR prepared; nothing created." }, audit_events: [] },
  "run-pr-1": { ...featured[2], current_node: "publish_or_escalate", publish: { ok: true, mode: "live", delivery: "draft_pr", draft: true, pull_request_url: featured[2].pull_request_url }, audit_events: [] },
};
const me = { github_login: "octo-tester", expires_at: new Date(NOW + 5 * 3600000).toISOString(), tenants: [{ tenant_id: "gh-1001", role: "operator", github_login: "octo-tester", account_type: "User" }, { tenant_id: "gh-2002", role: "reader", github_login: "acme-platform", account_type: "Organization" }] };
const metrics = { runs_total: runs.length, patch_attempts_total: 61, avg_run_duration_seconds: 372, by_terminal_status: { success_draft_pr_ready: 1, success_fix_proposed: 1, escalated: 83, failed_closed: 42, cancelled: 1, running: 1 }, feedback: { events_total: 6, by_outcome: { accepted: 4, edited: 1, rejected: 1 } }, publish_modes: { dry_run: 2, live: 1 } };
const verdict = { go: false, checks: [{ id: "partner_mode_set", ok: true, detail: "RAPHAEL_PARTNER_MODE=dry_run" }, { id: "default_safe_partner", ok: true, detail: "partner dry_run" }, { id: "empty_allowlist_blocks_live", ok: true, detail: "allowlist empty" }, { id: "no_auto_merge_configured", ok: true, detail: "unset" }, { id: "llm_default_off_for_pilot", ok: false, detail: "RAPHAEL_LLM_DIAGNOSIS=1" }], failed: ["llm_default_off_for_pilot"], recommendation: "NO-GO" };

const seen = [];
let spawned = 0;
const send = (res, status, body, headers = {}) => { res.writeHead(status, { "content-type": "application/json", ...headers }); res.end(JSON.stringify(body)); };
const core = http.createServer((req, res) => {
  const url = new URL(req.url, "http://x");
  const path = url.pathname.replace(/\/$/, "");
  let raw = "";
  req.on("data", (chunk) => { raw += chunk; });
  req.on("end", () => {
    const body = raw ? JSON.parse(raw) : {};
    seen.push({ method: req.method, path, query: url.search, body });
    if (path === "/v1/me") return send(res, 200, me);
    if (path === "/v1/metrics") return send(res, 200, metrics);
    if (path === "/v1/connectors") return send(res, 200, { connectors: [] });
    if (path === "/v1/pilot/go-nogo") return send(res, 409, verdict);
    if (path === "/v1/webhook-token") return send(res, 200, { tenant_id: "gh-1001", token: "whk_test_5f2c9a81d7e04b36" });
    if (path === "/v1/auth/logout") return send(res, 200, { logged_out: true });
    if (path === "/v1/tenant" && req.method === "DELETE") return body.confirm === "gh-1001" ? send(res, 200, { tenant_id: "gh-1001", deleted: true, counts: { runs: 130, feedback: 6 } }) : send(res, 400, { error: { code: "invalid_request", message: "send confirm" } });
    if (path === "/v1/runs" && req.method === "GET") {
      const q = url.searchParams;
      let list = runs.filter((r) => (!q.get("owner") || r.repository.owner === q.get("owner")) && (!q.get("repo") || r.repository.name === q.get("repo")) && (!q.get("status") || r.status === q.get("status")));
      if (q.get("cursor")) list = list.slice(list.findIndex((r) => r.run_id === q.get("cursor")) + 1);
      const limit = Number(q.get("limit") || 20);
      const page = list.slice(0, limit);
      return send(res, 200, { runs: page, limit, ...(list.length > limit ? { next_cursor: page[page.length - 1].run_id } : {}) });
    }
    const detail = /^\/v1\/runs\/([\w.-]+)$/.exec(path);
    if (detail) { const found = records[detail[1]] || runs.find((r) => r.run_id === detail[1]); return found ? send(res, 200, { audit_events: [], ...found }) : send(res, 404, { error: { code: "not_found", message: "run not found" } }); }
    const action = /^\/v1\/runs\/([\w.-]+)\/actions$/.exec(path);
    if (action) {
      const id = action[1];
      if (id === "run-limited") return send(res, 429, { error: { code: "rate_limited", message: "too many run actions", retryable: true } }, { "retry-after": "17" });
      if (id === "run-gated") return send(res, 403, { error: { code: "partner_gate", message: "repository is not on the allowlist" } });
      if (id === "run-conflict") return send(res, 409, { error: { code: "conflict_state", message: "retry not needed" } });
      if (body.verb === "retry") {
        const child = row(`run-retry-${++spawned}`, "pending", "northstar", "checkout", 0, { parent_run_id: id });
        runs.unshift(child);
        return send(res, 200, { verb: "retry", source_run_id: id, result_run_id: child.run_id, status: "pending", message: "retry created" });
      }
      if (body.verb === "cancel") { const target = runs.find((r) => r.run_id === id); if (target) { target.status = "cancelled"; target.updated_at = new Date().toISOString(); } if (records[id]) records[id].status = "cancelled"; return send(res, 200, { verb: "cancel", source_run_id: id, result_run_id: id, status: "cancelled" }); }
      return send(res, 200, { verb: body.verb, source_run_id: id, result_run_id: id, status: "escalated" });
    }
    send(res, 404, { error: { code: "not_found", message: "not found" } });
  });
}).listen(8098, "127.0.0.1");

const PORT = 3121;
const server = spawn("npx", ["next", "start", "-p", String(PORT)], { env: { ...process.env, RAPHAEL_CORE_URL: "http://127.0.0.1:8098" }, stdio: "ignore", detached: true });
await new Promise((resolve) => setTimeout(resolve, 6000));

const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROME || "/usr/bin/google-chrome" });
let failed = false;
const check = (name, ok, detail = "") => { console.log(`${ok ? "ok  " : "FAIL"} ${name}${ok ? "" : ` ${detail}`}`); failed ||= !ok; };

async function open(viewport = { width: 1360, height: 900 }) {
  const context = await browser.newContext({ viewport });
  await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: `http://localhost:${PORT}` });
  await context.addCookies([{ name: "raphael_session", value: "test", url: `http://localhost:${PORT}` }]);
  const page = await context.newPage();
  await page.goto(`http://localhost:${PORT}/console/`);
  await page.waitForSelector(".stat-strip", { timeout: 15000 });
  return { context, page };
}
const shot = async (page, name) => { await page.waitForTimeout(500); return page.screenshot({ path: `${out}/${name}.png` }); };
const toast = (page) => page.locator(".toast").innerText();

try {
  const { context, page } = await open();
  await page.waitForTimeout(800);

  // 1. Overview metrics come from /v1/metrics.
  const strip = await page.locator(".stat-strip").innerText();
  check("overview shows runs total from /v1/metrics", strip.includes("130") && strip.includes("6m 12s") && strip.includes("42 failed closed"), strip.replace(/\n/g, " | "));
  check("overview shows verdict counts, no trend", (await page.locator(".stat-note").first().innerText()).includes("4 accepted · 1 edited · 1 rejected"));
  await shot(page, "01-overview-metrics");
  await page.click('.nav [data-open-view="progress"]');
  await page.click('[data-run-id="run-live-1"]');
  await page.waitForSelector('[data-action="cancel"]');
  check("running run offers Cancel and no Retry", !(await page.locator('.detail-card [data-action="retry"]').count()));
  await shot(page, "02-running-run-actions");

  // 2. Cancel asks first, then cancels.
  await page.click('[data-action="cancel"]');
  await page.waitForSelector("[data-confirm-cancel]");
  await shot(page, "03-cancel-confirm");
  await page.click("[data-confirm-cancel]");
  await page.waitForFunction(() => document.querySelector(".toast")?.textContent.includes("Cancelled"));
  check("cancel sent verb cancel", seen.some((r) => r.path === "/v1/runs/run-live-1/actions" && r.body.verb === "cancel"));

  // 3. Dry run notice and Copy fix.
  await page.goto(`http://localhost:${PORT}/console/#overview/review`);
  await page.click('[data-run-id="run-dry-1"]');
  await page.waitForSelector(".dry-run-notice");
  const notice = await page.locator(".dry-run-notice").innerText();
  check("dry run says no PR was opened and how to enable publishing", /no pull request opened/.test(notice) && /How to turn publishing on/.test(notice));
  await page.locator(".dry-run-notice summary").click();
  await shot(page, "04-dry-run-notice");
  await page.click('[data-action="copy-fix"]');
  await page.waitForFunction(() => document.querySelector(".toast")?.textContent.includes("Fix copied"));
  check("Copy fix copies the diff", (await page.evaluate(() => navigator.clipboard.readText())).includes("+              path: /healthz"));
  await page.click('[data-run-id="run-pr-1"]');
  await page.waitForTimeout(600);
  check("a live draft PR run shows no dry-run notice", (await page.locator(".dry-run-notice").count()) === 0);

  // 4. Error messages per code.
  await page.goto(`http://localhost:${PORT}/console/#overview/attention`);
  for (const [id, tag, pattern] of [["run-limited", "05-error-429", /Try again in 17 seconds/], ["run-gated", "06-error-partner-gate", /safety gate.*Nothing was changed/]]) {
    await page.click(`[data-run-id="${id}"]`);
    await page.waitForSelector('[data-action="retry"]');
    await page.click('[data-action="retry"]');
    await page.waitForFunction((source) => new RegExp(source).test(document.querySelector(".toast.error")?.textContent || ""), pattern.source, { timeout: 8000 }).catch(() => {});
    const text = await toast(page);
    check(`${id}: ${pattern}`, pattern.test(text), text);
    await shot(page, tag);
  }
  await page.goto(`http://localhost:${PORT}/console/#overview/recent`);
  await page.waitForSelector('[data-run-id="run-conflict"]');
  await page.click('[data-run-id="run-conflict"]');
  await page.click('[data-action="retry"]');
  await page.waitForFunction(() => /still going/.test(document.querySelector(".toast.error")?.textContent || ""), null, { timeout: 8000 }).catch(() => {});
  const conflict = await toast(page);
  check("conflict_state is explained", /still going/.test(conflict), conflict);
  await shot(page, "07-error-conflict-state");

  // 5. Retry opens the new run.
  await page.click('[data-run-id="run-dry-1"]').catch(() => {});
  await page.goto(`http://localhost:${PORT}/console/#overview/review`);
  await page.click('[data-run-id="run-dry-1"]');
  await page.click('[data-action="retry"]');
  await page.waitForFunction(() => document.querySelector(".detail-id")?.textContent.includes("run-retry-1"), null, { timeout: 8000 }).catch(() => {});
  const detailId = await page.locator(".detail-id").innerText();
  check("retry navigates to the new run", detailId.includes("run-retry-1") && page.url().includes("#overview/progress"), `${detailId} ${page.url()}`);
  await shot(page, "08-retry-opens-new-run");

  // 6. Recent runs: server filters and Load more.
  await page.goto(`http://localhost:${PORT}/console/#overview/recent`);
  await page.waitForSelector("#run-repo");
  const before = await page.locator(".run-list .run-row").count();
  check("recent lists the first page", before >= 100, String(before));
  await page.click('[data-action="load-more"]');
  await page.waitForFunction((n) => document.querySelectorAll(".run-list .run-row").length > n, before);
  check("Load more sends next_cursor", seen.some((r) => r.path === "/v1/runs" && r.query.includes("cursor=run-old-")));
  await shot(page, "09-recent-load-more");
  await page.fill("#run-repo", "acme-platform/service-3");
  await page.press("#run-repo", "Tab");
  await page.waitForFunction(() => [...document.querySelectorAll(".run-list .run-row strong")].every((el) => el.textContent.includes("service-3")) && document.querySelectorAll(".run-list .run-row").length > 0);
  await page.selectOption("#run-status", "failed_closed");
  await page.waitForFunction(() => document.querySelectorAll(".run-list .run-row").length > 0 && [...document.querySelectorAll(".run-list .run-row .status-badge")].every((el) => el.textContent.includes("Failed closed")));
  check("repo and status filters go to the server", seen.some((r) => r.path === "/v1/runs" && r.query.includes("owner=acme-platform") && r.query.includes("repo=service-3") && r.query.includes("status=failed_closed")));
  await page.fill("#run-search", "zzz-none");
  await page.waitForSelector(".run-list .empty-state");
  check("search narrows the loaded rows", /No matching runs/.test(await page.locator(".run-list").innerText()));
  await page.fill("#run-search", "");
  await shot(page, "10-recent-filters");

  // 7. Settings (operator).
  await page.click('.nav [data-open-view="settings"]');
  await page.waitForSelector(".set-checks");
  const settings = await page.locator(".set-grid").innerText();
  check("settings shows account, role, publish mode and plain checks", /octo-tester/.test(settings) && /Operator/.test(settings) && /Dry run: nothing is posted/.test(settings) && /Core-side model diagnosis is off/.test(settings));
  check("webhook bearer is hidden until revealed", !(await page.content()).includes("whk_test_5f2c9a81d7e04b36"));
  await shot(page, "11-settings-top");
  await page.click("[data-settings-reveal-token]");
  await page.waitForSelector("[data-secret]");
  check("reveal shows the bearer", (await page.locator("[data-secret]").innerText()).includes("whk_test_5f2c9a81d7e04b36"));
  await page.click("[data-settings-copy-token]");
  await page.waitForFunction(() => document.querySelector(".toast")?.textContent.includes("copied"));
  check("bearer copy works", (await page.evaluate(() => navigator.clipboard.readText())) === "whk_test_5f2c9a81d7e04b36");
  await page.locator('[aria-labelledby="set-webhook"]').scrollIntoViewIfNeeded();
  await page.evaluate(() => document.querySelector(".main-content").scrollTo({ top: 99999 }));
  await page.waitForTimeout(300);
  check("delete is disabled until the id is typed", await page.locator("[data-delete-submit]").isDisabled());
  await page.fill("[data-delete-confirm]", "gh-100");
  check("a partial id keeps delete disabled", await page.locator("[data-delete-submit]").isDisabled());
  await page.fill("[data-delete-confirm]", "gh-1001");
  check("the exact id enables delete", await page.locator("[data-delete-submit]").isEnabled());
  await shot(page, "12-settings-token-and-delete");
  await page.click("[data-delete-submit]");
  await page.waitForURL(`http://localhost:${PORT}/`, { timeout: 10000 }).catch(() => {});
  check("delete calls DELETE /v1/tenant with the confirm and signs out", seen.some((r) => r.method === "DELETE" && r.path === "/v1/tenant" && r.body.confirm === "gh-1001") && seen.some((r) => r.path === "/v1/auth/logout"));
  await context.close();

  // 8. Reader: everything gated.
  const reader = await open();
  const rp = reader.page;
  await rp.evaluate(() => localStorage.setItem("raphael.tenant", "gh-2002"));
  await rp.reload();
  await rp.waitForSelector(".stat-strip");
  await rp.click('.nav [data-open-view="attention"]');
  await rp.click('[data-run-id="run-gated"]').catch(() => {});
  await rp.waitForSelector(".role-note");
  check("reader sees disabled actions and a role note", (await rp.locator('[data-action="retry"]').isDisabled()) && /operator role/.test(await rp.locator(".role-note").innerText()));
  await shot(rp, "13-reader-run-actions");
  await rp.click('.nav [data-open-view="settings"]');
  await rp.waitForSelector(".set-grid");
  const gated = await rp.locator(".set-grid").innerText();
  check("reader sees no checks, token or delete", /Only operators can/.test(gated) && !(await rp.locator("[data-settings-reveal-token], [data-delete-confirm]").count()));
  await shot(rp, "14-settings-reader");
  await reader.context.close();
} catch (error) {
  console.log("FAIL script error", error.message);
  failed = true;
}
await browser.close();
core.close();
try { process.kill(-server.pid); } catch { server.kill(); }
process.exit(failed ? 1 : 0);
