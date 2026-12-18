import assert from "node:assert/strict";
import { test } from "node:test";

import { actionBarMarkup, actionErrorMessage, actionSuccessMessage, availableVerbs, copyText, deliveryPatch, dryRunNotice, dryRunNoticeMarkup, parseRetryAfter } from "../src/run-actions.js";

test("cancel is for runs in flight, retry for runs that ended", () => {
  assert.deepEqual(availableVerbs("running"), { cancel: true, escalate: true, retry: false });
  assert.deepEqual(availableVerbs("pending"), { cancel: true, escalate: true, retry: false });
  for (const status of ["escalated", "failed_closed", "cancelled", "success_fix_proposed", "success_draft_pr_ready"]) {
    assert.deepEqual(availableVerbs(status), { cancel: false, escalate: false, retry: true }, status);
  }
});

test("Copy fix prefers the active patch diff, then file hunks, then the fix snippet", () => {
  const patches = [{ patch_id: "p1", unified_diff: "old" }, { patch_id: "p2", files: [{ unified_diff_hunk: "@@ a" }, { unified_diff_hunk: "@@ b" }] }];
  assert.equal(deliveryPatch({ candidate_patches: patches, active_patch_id: "p1" }), "old");
  assert.equal(deliveryPatch({ candidate_patches: patches, active_patch_id: "p2" }), "@@ a\n@@ b");
  assert.equal(deliveryPatch({ candidate_patches: patches }), "@@ a\n@@ b");
  assert.equal(deliveryPatch({ candidate_patches: [], publish: { fix_snippet: "set key to db_password" } }), "set key to db_password");
  assert.equal(deliveryPatch({ candidate_patches: [{ patch_id: "p", files: [{}] }], publish: { fix_snippet: "  " } }), "");
  assert.equal(deliveryPatch(null), "");
});

test("Retry-After reads seconds or an HTTP date", () => {
  assert.equal(parseRetryAfter("17"), 17);
  assert.equal(parseRetryAfter(" 0 "), 0);
  assert.equal(parseRetryAfter("Wed, 21 Oct 2026 07:28:30 GMT", Date.parse("Wed, 21 Oct 2026 07:28:00 GMT")), 30);
  assert.equal(parseRetryAfter("soon"), null);
  assert.equal(parseRetryAfter(null), null);
});

test("every error code has a message that says what to do", () => {
  const msg = (code, verb, extra = {}) => actionErrorMessage({ code, message: "", ...extra }, verb);
  assert.match(msg("unauthorized"), /Sign in again/);
  assert.match(msg("forbidden"), /operator role/);
  assert.match(msg("partner_gate"), /safety gate.*Nothing was changed.*Settings/);
  assert.match(msg("conflict_state", "cancel"), /already finished/);
  assert.match(msg("conflict_state", "retry"), /still going/);
  assert.match(msg("conflict_idempotency"), /earlier action/);
  assert.match(msg("not_found"), /no longer exists/);
  assert.match(msg("something_new", "retry", { message: "boom" }), /boom/);
  assert.match(msg("", "retry"), /could not be completed/);
});

test("a 429 names the wait from Retry-After and says nothing changed", () => {
  assert.match(actionErrorMessage({ status: 429, code: "rate_limited", retryAfter: 17 }, "retry"), /Nothing was changed\. Try again in 17 seconds/);
  assert.match(actionErrorMessage({ status: 429, retryAfter: 1 }), /in 1 second\./);
  assert.match(actionErrorMessage({ status: 429, retryAfter: 120 }), /in about 2 minutes/);
  assert.match(actionErrorMessage({ status: 429 }), /in a moment/);
});

test("server detail is kept next to the explanation without repeating it", () => {
  assert.match(actionErrorMessage({ code: "partner_gate", message: "repo not allowlisted" }), /\(repo not allowlisted\)/);
  assert.match(actionErrorMessage({ code: "conflict_state", message: "cannot cancel run in status escalated" }, "annotate"), /\(cannot cancel/);
});

test("success messages point at the new run after a retry", () => {
  assert.match(actionSuccessMessage("retry", { result_run_id: "run-new" }, "run-old"), /run-new/);
  assert.match(actionSuccessMessage("cancel", {}, "run-1"), /Cancelled run-1/);
  assert.match(actionSuccessMessage("escalate", {}, "run-1"), /Handed run-1 to a person/);
});

const dryRun = { run_id: "r1", status: "success_fix_proposed", failure_class: "probe_misconfiguration", candidate_patches: [{ patch_id: "p", unified_diff: "d" }], validation_results: [{ passed: true }], publish: { ok: true, mode: "dry_run", delivery: "draft_pr" } };

test("a validated dry run says no PR was opened and how to turn publishing on", () => {
  const notice = dryRunNotice(dryRun);
  assert.match(notice.title, /no pull request opened/);
  assert.match(notice.body, /passed validation/);
  assert.ok(notice.steps.some((step) => step.includes("RAPHAEL_PUBLISH_MODE=live") && step.includes("probe_misconfiguration")));
  const html = dryRunNoticeMarkup(dryRun);
  assert.ok(html.includes("How to turn publishing on") && html.includes("no pull request opened"));
  assert.match(dryRunNotice({ ...dryRun, publish: { mode: "dry_run", delivery: "issue_snippet" } }).title, /nothing posted/);
});

test("the notice stays away from live, failed and fix-less runs", () => {
  assert.equal(dryRunNotice({ ...dryRun, publish: { ok: true, mode: "live" } }), null);
  assert.equal(dryRunNotice({ ...dryRun, publish: { ok: false, mode: "dry_run" } }), null);
  assert.equal(dryRunNotice({ ...dryRun, candidate_patches: [] }), null);
  assert.equal(dryRunNotice({ status: "running" }), null);
  assert.equal(dryRunNoticeMarkup({ status: "running" }), "");
});

test("action buttons are disabled for readers and never claim a dry run shipped", () => {
  const running = actionBarMarkup({ run_id: "r1", status: "running" }, { operator: true });
  assert.ok(running.includes('data-action="cancel"') && running.includes('data-action="escalate"') && !running.includes('data-action="retry"'));
  assert.ok(!running.includes("disabled") && !running.includes("copy-fix"));
  const ended = actionBarMarkup(dryRun, { operator: false, workspace: "acme" });
  assert.ok(ended.includes('data-action="retry"') && ended.includes('data-action="copy-fix"') && !ended.includes('data-action="cancel"'));
  assert.equal(ended.match(/data-action="(retry|feedback)"[^>]*disabled/g).length, 2);
  assert.ok(!/data-action="copy-fix"[^>]*disabled/.test(ended), "copying a fix is read-only");
  assert.ok(ended.includes("operator role on acme"));
  assert.ok(!/ship|publish/i.test(ended.replace(/role-note.*$/, "")), "labels must not imply shipping");
});

test("copyText uses the clipboard and falls back when it is blocked", async () => {
  let copied = "";
  assert.equal(await copyText("diff", {}, { clipboard: { writeText: async (value) => { copied = value; } } }), true);
  assert.equal(copied, "diff");
  const body = []; let executed = "";
  const doc = {
    body: { append: (node) => body.push(node) },
    createElement: () => ({ style: {}, setAttribute() {}, select() { executed = this.value; }, remove() { body.pop(); } }),
    execCommand: (name) => name === "copy",
  };
  assert.equal(await copyText("fallback", doc, { clipboard: { writeText: async () => { throw new Error("denied"); } } }), true);
  assert.equal(executed, "fallback");
  assert.equal(body.length, 0);
  assert.equal(await copyText("x", { ...doc, execCommand: () => false }, {}), false);
});
