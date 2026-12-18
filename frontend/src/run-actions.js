// Run actions: what the console offers on a run, the copy for each outcome and error, and the
// "Copy fix" payload. Pure, so tests can import it. Verbs and error codes mirror
// POST /v1/runs/{id}/actions (agent/raphael_agent/runs.py, http_api/app.py).

export const IN_FLIGHT = new Set(["pending", "running"]);

// cancel is legal only while a run is in flight; retry only once it has ended.
// "Hand to a person" (escalate) is offered in flight, where it stops the run.
export function availableVerbs(status) {
  const inFlight = IN_FLIGHT.has(status);
  return { cancel: inFlight, escalate: inFlight, retry: !inFlight };
}

const text = (value) => (typeof value === "string" && value.trim() ? value : "");

// The fix as a person would paste it: the active (else latest) patch's unified diff, then
// its files' hunks, then the fix snippet a dry run prepared. Empty when the run has none.
export function deliveryPatch(run) {
  const patches = Array.isArray(run?.candidate_patches) ? run.candidate_patches : [];
  const chosen = patches.find((patch) => patch?.patch_id === run?.active_patch_id) || patches[patches.length - 1];
  if (chosen) {
    if (text(chosen.unified_diff)) return chosen.unified_diff;
    const hunks = (chosen.files || []).map((file) => text(file?.unified_diff_hunk)).filter(Boolean);
    if (hunks.length) return hunks.join("\n");
  }
  return text(run?.publish?.fix_snippet);
}

export const NO_FIX_NOTE = "This run has no patch or fix snippet to copy yet.";

// Seconds from a Retry-After header: whole seconds, or an HTTP date relative to `now`.
export function parseRetryAfter(value, now = Date.now()) {
  const raw = String(value ?? "").trim();
  if (!raw) return null;
  if (/^\d+$/.test(raw)) return Number(raw);
  const at = Date.parse(raw);
  return Number.isNaN(at) ? null : Math.max(0, Math.ceil((at - now) / 1000));
}

function wait(seconds) {
  if (seconds == null) return "in a moment";
  if (seconds < 60) return `in ${seconds} second${seconds === 1 ? "" : "s"}`;
  const minutes = Math.ceil(seconds / 60);
  return `in about ${minutes} minute${minutes === 1 ? "" : "s"}`;
}

// Error envelope code (+ status, Retry-After) to a sentence that says what happened and
// what to do. `error` carries .code, .status, .retryAfter and .message (see request()).
export function actionErrorMessage(error, verb = "") {
  const detail = error?.message || "";
  const extra = (copy) => (detail && !copy.includes(detail) ? `${copy} (${detail})` : copy);
  if (error?.status === 429 || error?.code === "rate_limited") {
    return `Too many actions in a short time. Nothing was changed. Try again ${wait(error?.retryAfter)}.`;
  }
  switch (error?.code) {
    case "unauthorized":
      return "Your session has ended. Sign in again, then repeat this.";
    case "forbidden":
      return extra("You can view this run but not act on it. Run actions need the operator role on this workspace.");
    case "partner_gate":
      return extra("A safety gate blocked this. The workspace’s publish mode or repository allowlist doesn’t permit it. Nothing was changed. The Settings page shows the current gates.");
    case "conflict_state":
      if (verb === "cancel") return "This run already finished, so it can’t be cancelled. Refresh to see its final state.";
      if (verb === "retry") return "This run is still going. Wait for it to finish or cancel it, then retry.";
      if (verb === "escalate") return "This run already finished, so it can’t be handed to a person. Refresh to see its final state.";
      return extra("The run is in a state that doesn’t allow this. Refresh to see where it is.");
    case "conflict_idempotency":
      return "That request reused an earlier action with different details. Try the action again.";
    case "not_found":
      return "This run no longer exists or isn’t visible in this workspace. Refresh the list.";
    case "invalid_request":
      return extra("Raphael core rejected the request.");
    default:
      return detail || "The action could not be completed. Nothing was changed.";
  }
}

export function actionSuccessMessage(verb, response, runId) {
  if (verb === "retry") return `Started a new run, ${response?.result_run_id || "opening it now"}`;
  if (verb === "cancel") return `Cancelled ${runId}`;
  if (verb === "escalate") return `Handed ${runId} to a person`;
  return response?.message || `Done for ${runId}`;
}

// A dry run that holds a fix: it validated but nothing was posted, so say that plainly.
// Null for runs that published live, failed to publish, or have no fix.
export function dryRunNotice(run) {
  const publish = run?.publish;
  if (!publish) return null;
  const dry = publish.mode === "dry_run" || Boolean(publish.dry_run);
  if (!dry || publish.ok === false || !deliveryPatch(run)) return null;
  const validated = (run.validation_results || []).some((result) => result?.passed);
  const snippet = publish.delivery === "issue_snippet";
  return {
    title: snippet ? "Fix prepared, nothing posted" : "Fix prepared, no pull request opened",
    body: `${validated ? "The fix passed validation, but " : ""}Raphael is in dry-run mode, so ${snippet ? "no comment was posted on the issue" : "no branch or pull request was created on GitHub"}. Copy the fix below to apply it yourself.`,
    steps: [
      "Publishing is a setting on your Raphael core, not a button here.",
      "To allow live draft PRs, set RAPHAEL_PARTNER_MODE=allowlist, RAPHAEL_PUBLISH_MODE=live and RAPHAEL_LIVE_PUBLISH_FAILURE_CLASSES to include " + (run.failure_class || "the failure class") + ", add a GitHub token, then redeploy.",
      "After that, use Retry on this run to open a draft PR for review.",
    ],
  };
}

const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[char]));

// The action row under the run header. `icons` supplies the glyphs; `operator` is whether
// the signed-in role may act. Copy fix reads the run, so it works for any role.
export function actionBarMarkup(run, { operator, icons = {}, workspace = "this workspace" }) {
  const verbs = availableVerbs(run.status);
  const id = esc(run.run_id);
  const gate = operator ? "" : `disabled title="Needs the operator role"`;
  const fix = deliveryPatch(run);
  const buttons = [
    verbs.retry ? `<button type="button" class="outline-button small" data-action="retry" data-run="${id}" ${gate}>${icons.refresh || ""} Retry as a new run</button>` : "",
    verbs.escalate ? `<button type="button" class="outline-button small" data-action="escalate" data-run="${id}" ${gate}>Hand to a person</button>` : "",
    verbs.cancel ? `<button type="button" class="outline-button small danger" data-action="cancel" data-run="${id}" ${gate}>Cancel run</button>` : "",
    fix ? `<button type="button" class="outline-button small" data-action="copy-fix" data-run="${id}">${icons.copy || ""} Copy fix</button>` : "",
    `<button type="button" class="primary-button small" data-action="feedback" data-run="${id}" ${gate}>Rate the outcome</button>`,
  ].join("");
  const note = operator ? "" : `<p class="role-note">View only. Retrying, cancelling, handing off and rating need the operator role on ${esc(workspace)}.</p>`;
  return `<div class="detail-actions">${buttons}</div>${note}`;
}

export function dryRunNoticeMarkup(run) {
  const notice = dryRunNotice(run);
  if (!notice) return "";
  return `<div class="detail-section dry-run-notice" role="note"><strong>${esc(notice.title)}</strong><p>${esc(notice.body)}</p><details><summary>How to turn publishing on</summary><ol>${notice.steps.map((step) => `<li>${esc(step)}</li>`).join("")}</ol></details></div>`;
}

// Copy text with the Clipboard API, falling back to a hidden textarea where it is blocked.
export async function copyText(value, doc = document, nav = navigator) {
  try {
    await nav.clipboard.writeText(value);
    return true;
  } catch {
    const area = doc.createElement("textarea");
    area.value = value;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    doc.body.append(area);
    area.select();
    let ok = false;
    try { ok = doc.execCommand("copy"); } catch { ok = false; }
    area.remove();
    return ok;
  }
}
