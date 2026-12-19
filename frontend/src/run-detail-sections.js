// Run detail sections rendered from a full run record (contracts/agent/run_record.json).
// Every section returns "" when its fields are empty, so the panel never shows empty shells.

const NODES = ["ingest", "evidence", "diagnose", "reproduce", "localize", "patch", "validate", "publish_or_escalate"];
const IGNIS = `<img class="ignis-mark" src="/brands/ignis-logo-white.png" alt="" aria-hidden="true">`;
const TERMINAL = ["success_draft_pr_ready", "success_fix_proposed", "escalated", "failed_closed", "cancelled"];

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[char]));
}

function label(value) {
  return String(value || "").replaceAll("_", " ").replace(/\b\w/g, (m) => m.toUpperCase());
}

function when(value) {
  const date = new Date(value);
  if (!value || Number.isNaN(date.getTime())) return esc(value || "");
  return esc(new Intl.DateTimeFormat("en", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", second: "2-digit" }).format(date));
}

function pct(value) {
  return typeof value === "number" ? `${Math.round(value * 100)}%` : "—";
}

function has(value) {
  if (value == null || value === "") return false;
  if (Array.isArray(value)) return value.length > 0;
  if (typeof value === "object") return Object.values(value).some(has);
  return true;
}

function chip(text, tone = "") {
  return `<span class="rd-chip ${tone}">${esc(text)}</span>`;
}

function link(url, text) {
  return /^https?:\/\//.test(url || "") ? `<a href="${esc(url)}" target="_blank" rel="noreferrer">${esc(text || url)}</a>` : esc(text || url);
}

// Key/value grid; rows with empty values are dropped. Values are pre-escaped HTML.
function kv(rows) {
  const kept = rows.filter(([, value]) => value !== "" && value != null);
  return kept.length ? `<dl class="rd-kv">${kept.map(([key, value]) => `<div><dt>${esc(key)}</dt><dd>${value}</dd></div>`).join("")}</dl>` : "";
}

function section(title, subtitle, body, mark = "") {
  return { title, subtitle, body, mark };
}

// Ignis (the sandbox executor) is working on this run right now.
function sandboxRunning(run) {
  return run.status === "running" && ["reproduce", "validate"].includes(run.current_node);
}

function statusTone(status) {
  if (["passed", "allowed", "allow", "completed", "live"].includes(status)) return "good";
  if (["failed", "rejected", "deny", "blocked"].includes(status)) return "bad";
  if (["needs_human", "escalate", "partial", "dry_run", "skipped", "unavailable", "recorded_stub"].includes(status)) return "warn";
  return "";
}

function pipelineSection(run) {
  const current = run.current_node;
  const terminal = TERMINAL.includes(run.status);
  const index = current ? NODES.indexOf(current) : -1;
  if (index < 0 && !run.attempt_count && !run.terminal_reason) return "";
  const budget = run.budget_snapshot || {};
  const steps = NODES.map((node, i) => {
    const state = i < index ? "done" : i === index ? "current" : "todo";
    return `<li class="rd-step ${state}" title="${esc(label(node))}"><span></span>${esc(label(node === "publish_or_escalate" ? "deliver" : node))}</li>`;
  }).join("");
  const attempts = run.attempt_count ? `${run.attempt_count.diagnosis ?? 0}${budget.max_diagnosis_attempts ? ` / ${budget.max_diagnosis_attempts}` : ""} diagnosis · ${run.attempt_count.patch ?? 0}${budget.max_patch_attempts ? ` / ${budget.max_patch_attempts}` : ""} patch` : "";
  return section("Pipeline progress", current && !terminal ? `Now in ${label(current)}` : "Where the run stopped", `${index >= 0 ? `<ol class="rd-steps${terminal ? " ended" : ""}">${steps}</ol>` : ""}${kv([["Attempts", esc(attempts)], ["Terminal reason", run.terminal_reason ? esc(label(run.terminal_reason)) : ""], ["Retry of", esc(run.parent_run_id || "")]])}`);
}

function contextSection(run) {
  const trigger = run.trigger || {};
  const corr = run.correlation || {};
  const resources = run.affected_resources || [];
  const rows = [
    ["Trigger", trigger.kind ? esc(label(trigger.kind)) : run.trigger_kind ? esc(label(run.trigger_kind)) : ""],
    ["Event", esc(trigger.event_id || "")],
    ["Received", trigger.received_at ? when(trigger.received_at) : ""],
    ["Environment", esc(run.target_environment || "")],
    ["Issue", run.issue_number ? `#${esc(run.issue_number)}${run.issue_title ? ` ${esc(run.issue_title)}` : ""}` : ""],
    ["Namespace", esc(corr.namespace || "")],
    ["Workload", esc(corr.workload || "")],
    ["Workflow", esc(corr.workflow_name || "")],
    ["Check", esc(corr.check_name || "")],
    ["Config path", corr.deployment_config_path ? `<code>${esc(corr.deployment_config_path)}</code>` : ""],
  ];
  const list = resources.length ? `<div class="rd-chips">${resources.map((r) => chip(`${r.kind}/${r.namespace ? `${r.namespace}/` : ""}${r.name}`)).join("")}</div>` : "";
  const body = kv(rows) + list;
  return body ? section("Trigger & context", "Where the failure came from", body) : "";
}

function signatureSection(run) {
  const sig = run.failure_signature || {};
  const norm = sig.normalized || {};
  if (!has(sig) && !run.failure_fingerprint) return "";
  const body = `<div class="fingerprint-box">${sig.key ? `<code>${esc(sig.key)}</code>` : `<span class="rd-meta">No failure signature observed yet</span>`}${kv([
    ["Class", sig.class ? esc(label(sig.class)) : ""],
    ["Confidence", sig.confidence != null ? pct(sig.confidence) : ""],
    ["Reason", esc(norm.reason || "")],
    ["Resource", norm.resource_name ? esc(`${norm.resource_kind ? `${norm.resource_kind}/` : ""}${norm.resource_name}`) : ""],
    ["Message", esc(norm.message || "")],
    ["Correlation key", run.correlation?.provisional_failure_key ? `<code>${esc(run.correlation.provisional_failure_key)}</code>` : ""],
  ])}${run.failure_fingerprint ? `<dl class="rd-kv rd-wide"><div><dt>Fingerprint</dt><dd><code>${esc(run.failure_fingerprint)}</code></dd></div></dl>` : ""}</div>`;
  return section("Failure signature", "Stable signal used for comparison", body);
}

function evidenceItem(item) {
  const source = typeof item.source === "object" && item.source ? item.source : { ref: item.source };
  const prov = item.provenance || {};
  const meta = [source.system && label(source.system), source.ref, item.collected_at && when(item.collected_at)].filter(Boolean);
  return `<div class="rd-evidence">
    <div class="rd-row">${chip(label(item.kind || "other"))}${item.redacted ? chip("redacted", "warn") : ""}<code class="rd-id">${esc(item.evidence_id || "")}</code></div>
    <strong>${esc(item.summary || item.title || "")}</strong>
    ${item.content_excerpt || item.body ? `<pre class="rd-pre">${esc(item.content_excerpt || item.body)}</pre>` : ""}
    <span class="rd-meta">${source.url ? link(source.url, meta.join(" · ") || source.url) : esc(meta.join(" · "))}</span>
    ${item.redacted && item.redaction_notes?.length ? `<span class="rd-meta">Redaction: ${esc(item.redaction_notes.join(", "))}</span>` : ""}
    ${prov.collector ? `<span class="rd-meta">Provenance: ${esc(prov.collector)}${prov.query ? ` · ${esc(prov.query)}` : ""}${prov.tool_version ? ` · ${esc(prov.tool_version)}` : ""}${prov.parent_evidence_ids?.length ? ` · from ${esc(prov.parent_evidence_ids.join(", "))}` : ""}</span>` : ""}
  </div>`;
}

function evidenceSection(run) {
  const items = run.evidence || [];
  const report = run.redaction_report || {};
  const cov = run.secret_coverage;
  if (!items.length && !has(report) && !cov) return "";
  const covText = cov ? `${(cov.references || []).length} secret references${cov.complete ? ", complete" : ", incomplete"}${cov.truncated ? ", truncated" : ""}` : "";
  const covStatus = cov ? Object.entries((cov.references || []).reduce((acc, ref) => ({ ...acc, [ref.status]: (acc[ref.status] || 0) + 1 }), {})).map(([status, n]) => `${n} ${label(status)}`).join(", ") : "";
  const summary = kv([
    ["Redacted items", report.items_redacted != null ? esc(report.items_redacted) : ""],
    ["Redaction notes", esc((report.notes || []).join("; "))],
    ["Secret coverage", esc(covText)],
    ["Secret status", esc(covStatus)],
  ]);
  const shown = items.slice(0, 3).map(evidenceItem).join("");
  const rest = items.length > 3 ? `<details class="rd-more"><summary>${items.length - 3} more evidence items</summary>${items.slice(3).map(evidenceItem).join("")}</details>` : "";
  return section("Evidence collected", `${items.length} signal${items.length === 1 ? "" : "s"} with redaction and provenance`, `${summary}<div class="rd-stack">${shown}${rest}</div>`);
}

function diagnosisSection(run) {
  const d = run.diagnosis || {};
  if (!has(d)) return "";
  const cls = d.classification || {};
  const confidence = d.confidence ?? cls.confidence;
  const threshold = d.confidence_threshold;
  const analyzer = d.analyzer;
  const meter = typeof confidence === "number" ? `<div class="rd-meter${typeof threshold === "number" && confidence < threshold ? " below" : ""}"><span style="width:${Math.min(100, Math.round(confidence * 100))}%"></span>${typeof threshold === "number" ? `<i style="left:${Math.round(threshold * 100)}%" title="Threshold ${pct(threshold)}"></i>` : ""}</div><span class="rd-meta">${pct(confidence)} confidence${typeof threshold === "number" ? ` · threshold ${pct(threshold)}${confidence < threshold ? " · below threshold" : ""}` : ""}</span>` : "";
  const hyps = [...(d.hypotheses || [])].sort((a, b) => (a.rank ?? 99) - (b.rank ?? 99)).map((h) => `<li class="${h.hypothesis_id === d.selected_hypothesis_id ? "selected" : ""}">
      <div class="rd-row"><b>#${esc(h.rank ?? "")}</b>${h.hypothesis_id === d.selected_hypothesis_id ? chip("selected", "good") : ""}${h.failure_class ? chip(label(h.failure_class)) : ""}<span class="rd-score">${pct(h.confidence)}</span></div>
      <p>${esc(h.statement)}</p>
      ${h.candidate_fix_hint ? `<span class="rd-meta">Fix hint: ${esc(h.candidate_fix_hint)}</span>` : ""}
      ${h.supporting_evidence_ids?.length ? `<span class="rd-meta">Supports: ${esc(h.supporting_evidence_ids.join(", "))}</span>` : ""}
      ${h.contradicting_evidence_ids?.length ? `<span class="rd-meta">Contradicts: ${esc(h.contradicting_evidence_ids.join(", "))}</span>` : ""}
    </li>`).join("");
  const body = `<div class="diagnosis-box"><div class="diagnosis-top"><strong>${esc(label(cls.failure_class || run.failure_class || "Pending diagnosis"))}</strong>${analyzer ? `<span>${chip(analyzer.mode === "llm" ? "LLM" : label(analyzer.mode), analyzer.mode === "deterministic" ? "good" : "")}</span>` : ""}</div>${d.summary ? `<p>${esc(d.summary)}</p>` : ""}${meter}</div>
    ${kv([["Category", cls.category ? esc(label(cls.category)) : ""], ["Blocked", esc(cls.blocked_reason || "")], ["Analyzer", analyzer ? esc(`${analyzer.name || ""}${analyzer.version ? ` v${analyzer.version}` : ""}`) : ""], ["Diagnosed", d.diagnosed_at ? when(d.diagnosed_at) : ""], ["Notes", esc(d.notes || "")]])}
    ${hyps ? `<ol class="rd-hyps">${hyps}</ol>` : ""}`;
  return section("Diagnosis", "Ranked hypotheses and confidence", body);
}

function modelSection(run) {
  const results = run.model_results || {};
  const entries = Object.entries(results).filter(([, value]) => value && typeof value === "object" && !Array.isArray(value));
  if (!entries.length) return "";
  const body = entries.map(([name, value]) => {
    const scalars = Object.entries(value).filter(([, v]) => v !== null && typeof v !== "object").slice(0, 8);
    const lists = Object.entries(value).filter(([, v]) => Array.isArray(v) && v.length).map(([k, v]) => `${label(k)}: ${v.length}`);
    return `<div class="rd-model"><div class="rd-row"><strong>${esc(label(name))}</strong>${value.abstained ? chip("abstained", "warn") : ""}</div>${kv(scalars.map(([k, v]) => [label(k), esc(typeof v === "number" && v > 0 && v < 1 ? v.toFixed(3) : String(v))]))}${lists.length ? `<span class="rd-meta">${esc(lists.join(" · "))}</span>` : ""}</div>`;
  }).join("");
  return section("Model signals", "Local model adapter outputs", `<div class="rd-stack">${body}</div>`);
}

function localizationSection(run) {
  const candidates = run.fault_candidates || [];
  const result = run.localization_result || {};
  const hunks = run.changed_diff_hunks || [];
  const traces = run.healthy_trace_comparisons || [];
  if (!candidates.length && !has(result) && !hunks.length && !traces.length) return "";
  const list = [...candidates].sort((a, b) => (b.score ?? 0) - (a.score ?? 0)).map((c) => `<li>
      <div class="rd-row"><code>${esc(c.path)}${c.line ? `:${esc(c.line)}` : ""}</code><span class="rd-score">${pct(c.score)}</span></div>
      <div class="rd-row">${c.state ? chip(label(c.state), c.state === "confirmed_fix" ? "good" : "") : ""}${c.candidate_type ? chip(label(c.candidate_type)) : ""}${c.symbol ? `<span class="rd-meta">${esc(c.symbol)}</span>` : ""}</div>
      ${c.mapping_methods?.length ? `<span class="rd-meta">Mapped by ${esc(c.mapping_methods.map(label).join(", "))}</span>` : ""}
      ${c.diff_hunk ? `<pre class="rd-pre">${esc(c.diff_hunk)}</pre>` : ""}
    </li>`).join("");
  const traceText = traces.map((t) => (t.reasons || []).map(label).join(", ")).filter(Boolean).join("; ");
  const body = `${list ? `<ol class="rd-list">${list}</ol>` : ""}${kv([
    ["Status", result.status ? esc(label(result.status)) : ""],
    ["Candidates", result.candidate_count != null ? esc(result.candidate_count) : ""],
    ["Baselines", result.baseline_count != null ? esc(result.baseline_count) : ""],
    ["Service", esc(result.service_name || "")],
    ["Changed hunks", hunks.length ? esc(hunks.length) : ""],
    ["Healthy trace", esc(traceText)],
  ])}`;
  return section("Localization", `${candidates.length} fault candidate${candidates.length === 1 ? "" : "s"}`, body);
}

function sandboxSection(run) {
  const repro = run.reproduction_result || {};
  const obs = run.runtime_observation || {};
  if (!run.sandbox_mode && !run.sandbox_id && !has(repro)) return "";
  const modeText = { live: "Live sandbox", recorded_stub: "Recorded stub (offline fixtures)", skipped: "Skipped" }[run.sandbox_mode] || label(run.sandbox_mode);
  const body = `<div class="rd-row">${sandboxRunning(run) ? `<span class="rd-chip running">${IGNIS}Ignis running</span>` : ""}${run.sandbox_mode ? chip(modeText, statusTone(run.sandbox_mode)) : ""}${repro.reproduced != null ? chip(repro.reproduced ? "reproduced" : "not reproduced", repro.reproduced ? "good" : "warn") : ""}</div>${kv([
    ["Sandbox", run.sandbox_id ? `<code>${esc(run.sandbox_id)}</code>` : ""],
    ["Backend", esc(run.sandbox_backend || "")],
    ["Matched expected", repro.matched_expected == null ? "" : repro.matched_expected ? "yes" : "no"],
    ["Signature", repro.signature_key ? `<code>${esc(repro.signature_key)}</code>` : ""],
    ["Message", esc(repro.message || "")],
    ["Artifacts", esc((repro.artifact_ids || []).join(", "))],
    ["Observed", esc([obs.reason, obs.message].filter(Boolean).join(": "))],
  ])}`;
  return section("Sandbox reproduction", "Ignis replay of the failure", body, IGNIS);
}

// Unified diff with per-line add/remove/hunk styling.
export function diffView(text) {
  const lines = String(text || "").replace(/\n$/, "").split("\n");
  return `<pre class="rd-diff">${lines.map((line) => {
    const kind = line.startsWith("@@") ? "hunk" : line.startsWith("+++") || line.startsWith("---") ? "file" : line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : "";
    return `<span class="${kind}">${esc(line) || " "}</span>`;
  }).join("")}</pre>`;
}

function patchFile(file, patch) {
  const head = `<div class="rd-row">${chip(label(file.action || "modify"))}<code>${esc(file.path)}</code></div>`;
  if (file.unified_diff_hunk) return `${head}${diffView(file.unified_diff_hunk)}`;
  if (!patch.unified_diff && file.content) return `${head}<details class="rd-more"><summary>Full file content (no diff recorded)</summary><pre class="rd-pre">${esc(file.content)}</pre></details>`;
  return head;
}

function patchSection(run) {
  const patches = run.candidate_patches || [];
  // Legacy summaries put fault candidates in candidate_patches; only render real proposals here.
  const proposals = patches.filter((p) => p && (p.patch_id || p.files));
  if (!proposals.length) return "";
  const body = proposals.map((p) => {
    const rationale = p.rationale || {};
    const active = run.active_patch_id && run.active_patch_id === p.patch_id;
    return `<div class="rd-patch${active ? " active" : ""}">
      <div class="rd-row"><strong>${esc(p.patch_id || "patch")}</strong>${active ? chip("active", "good") : ""}${p.policy_status ? chip(label(p.policy_status), statusTone(p.policy_status)) : ""}<span class="rd-meta">attempt ${esc(p.attempt ?? "—")}${p.hypothesis_id ? ` · ${esc(p.hypothesis_id)}` : ""}</span></div>
      ${rationale.summary ? `<p>${esc(rationale.summary)}</p>` : ""}
      ${kv([["Risk", esc(rationale.risk_notes || "")], ["Rollback", esc(rationale.rollback_notes || "")], ["Evidence", esc((rationale.evidence_ids || []).join(", "))]])}
      ${(p.policy_violations || []).length ? `<ul class="rd-violations">${p.policy_violations.map((v) => `<li><b>${esc(v.rule)}</b> ${esc(v.message)}${v.path ? ` <code>${esc(v.path)}</code>` : ""}</li>`).join("")}</ul>` : ""}
      ${p.unified_diff ? diffView(p.unified_diff) : ""}
      ${(p.files || []).map((file) => patchFile(file, p)).join("")}
    </div>`;
  }).join("");
  return section("Patch proposals", `${proposals.length} proposal${proposals.length === 1 ? "" : "s"} with policy status`, `<div class="rd-stack">${body}</div>`);
}

function policySection(run) {
  const decisions = run.policy_decisions || [];
  const rules = run.fix_rules || {};
  if (!decisions.length && !has(rules)) return "";
  const list = decisions.map((d) => `<li><div class="rd-row">${chip(label(d.decision), statusTone(d.decision))}<b>${esc(d.rule)}</b><span class="rd-meta">${when(d.at)}</span></div>${d.message ? `<p>${esc(d.message)}</p>` : ""}</li>`).join("");
  const rulesKv = has(rules) ? kv([
    ["Fix rules", esc(rules.source ? label(rules.source) : "")],
    ["Writable", esc((rules.writable_path_prefixes || []).join(", "))],
    ["Must", esc((rules.must || []).join("; "))],
    ["Must not", esc((rules.must_not || []).join("; "))],
    ["From", esc((rules.source_paths || []).join(", "))],
  ]) : "";
  return section("Policy decisions", "Gates applied before delivery", `${list ? `<ul class="rd-list">${list}</ul>` : ""}${rulesKv}`);
}

function validationSection(run) {
  const results = run.validation_results || [];
  if (!results.length) {
    if (!["running", "pending"].includes(run.status)) return "";
    return section("Sandbox validation", "Counterfactual proof before delivery", `<div class="rd-ignis-run">${IGNIS}<div><strong>Validation in progress</strong><p>Waiting for Ignis sandbox evidence and repeatability checks.</p></div></div>`, IGNIS);
  }
  const body = results.map((v, i) => `<div class="rd-validation">
      <div class="rd-row">${chip(v.passed ? "passed" : "failed", v.passed ? "good" : "bad")}${v.full_validation ? chip("full validation", "good") : chip("partial validation", "warn")}${v.fail_closed ? chip("fail closed", "bad") : ""}<span class="rd-meta">#${i + 1}${v.sandbox_id ? ` · ${esc(v.sandbox_id)}` : ""}</span></div>
      ${v.before_signature_key || v.after_signature_key ? `<div class="rd-sigflip"><code>${esc(v.before_signature_key || "—")}</code><span>→</span><code>${esc(v.after_signature_key || "—")}</code></div>` : ""}
      ${(v.checks || []).length ? `<ul class="rd-checks">${v.checks.map((c) => `<li>${chip(c.status, statusTone(c.status))}<b>${esc(c.name)}</b>${c.mandatory ? `<span class="rd-meta">mandatory</span>` : ""}${c.message ? `<p>${esc(c.message)}</p>` : ""}</li>`).join("")}</ul>` : ""}
    </div>`).join("");
  return section("Sandbox validation", "Counterfactual proof in the Ignis sandbox", `<div class="rd-stack">${body}</div>`, IGNIS);
}

function publishSection(run) {
  const pub = run.publish || {};
  const prUrl = pub.pull_request_url || run.pull_request_url;
  if (!has(pub)) return "";
  const dry = pub.mode === "dry_run" || pub.dry_run;
  const isIssue = pub.delivery === "issue_snippet";
  const prNumber = pub.pull_request_number || run.pull_request_number;
  const target = dry
    ? (pub.html_compare_url || prUrl ? `<a class="outline-button small" href="${esc(pub.html_compare_url || prUrl)}" target="_blank" rel="noreferrer">Preview the fix (no PR opened)</a>` : "")
    : isIssue
      ? (pub.issue_comment_url || run.issue_comment_url ? `<a class="outline-button small" href="${esc(pub.issue_comment_url || run.issue_comment_url)}" target="_blank" rel="noreferrer">Read the posted fix</a>` : "")
      : prUrl ? `<a class="outline-button small" href="${esc(prUrl)}" target="_blank" rel="noreferrer">Review your fix${prNumber ? ` · #${esc(prNumber)}` : ""}</a>` : "";
  const banner = dry
    ? `<div class="rd-banner warn"><strong>Dry run: nothing was published to GitHub</strong><p>${esc(pub.message || "The PR was prepared but no GitHub mutation happened.")}</p></div>`
    : `<div class="rd-banner ${pub.ok === false ? "bad" : "good"}"><strong>${pub.ok === false ? "Publish failed" : isIssue ? "Fix snippet posted" : pub.draft ? "Draft PR opened" : "Pull request opened"}</strong>${pub.message ? `<p>${esc(pub.message)}</p>` : ""}</div>`;
  const body = `${banner}<div class="rd-row">${chip(dry ? "dry run" : "live", dry ? "warn" : "good")}${pub.delivery ? chip(pub.delivery === "draft_pr" ? "Draft PR" : label(pub.delivery)) : ""}${pub.idempotent_replay ? chip("idempotent replay") : ""}${target}</div>${kv([
    ["Title", esc(pub.title || "")],
    ["Branch", pub.branch ? `<code>${esc(pub.branch)}</code>${pub.base_branch ? ` → <code>${esc(pub.base_branch)}</code>` : ""}` : ""],
    ["Files", esc((pub.committed_files || []).join(", "))],
    ["Result", pub.result_id || run.result_id ? `<code>${esc(pub.result_id || run.result_id)}</code>` : ""],
    ["Issue", pub.issue_number ? `#${esc(pub.issue_number)}` : ""],
    ["Error", esc(pub.error || "")],
  ])}${pub.fix_snippet ? `<details class="rd-more"><summary>Fix snippet</summary><pre class="rd-pre">${esc(pub.fix_snippet)}</pre></details>` : ""}`;
  return section("Delivery", dry ? "Dry run, not published" : "Published result", body);
}

function escalationSection(run) {
  const report = run.escalation_report || {};
  if (!has(report)) return "";
  const body = `<div class="rd-banner warn"><strong>${esc(label(report.reason_code || "escalated"))}</strong>${report.summary ? `<p>${esc(report.summary)}</p>` : ""}</div>${report.what_happened ? `<h4 class="rd-sub">What happened</h4><p>${esc(report.what_happened)}</p>` : ""}
  ${report.why_no_fix ? `<h4 class="rd-sub">Why no fix</h4><p>${esc(report.why_no_fix)}</p>` : ""}
  ${kv([
    ["Escalated", report.escalated_at ? when(report.escalated_at) : ""],
    ["Evidence", esc((report.evidence_ids || []).join(", "))],
  ])}
  ${(report.hypotheses_considered || []).length ? `<h4 class="rd-sub">Hypotheses considered</h4><ul class="rd-list">${report.hypotheses_considered.map((h) => `<li><div class="rd-row"><code class="rd-id">${esc(h.hypothesis_id)}</code><span class="rd-score">${pct(h.confidence)}</span></div><p>${esc(h.statement)}</p></li>`).join("")}</ul>` : ""}
  ${(report.attempts || []).length ? `<h4 class="rd-sub">Attempts</h4><ul class="rd-list">${report.attempts.map((a) => `<li><div class="rd-row">${chip(a.status, statusTone(a.status))}<b>${esc(label(a.kind))}</b>${a.patch_id ? `<code class="rd-id">${esc(a.patch_id)}</code>` : ""}</div>${a.detail ? `<p>${esc(a.detail)}</p>` : ""}</li>`).join("")}</ul>` : ""}
  ${(report.recommended_next_checks || []).length ? `<h4 class="rd-sub">Recommended next checks</h4><ul class="rd-checklist">${report.recommended_next_checks.map((c) => `<li>${esc(c)}</li>`).join("")}</ul>` : ""}`;
  return section("Escalation report", "Why Raphael handed this to a human", body);
}

function budgetSection(run) {
  const b = run.budget_snapshot || {};
  const usage = run.token_and_cost_usage || {};
  if (!has(b) && !has(usage)) return "";
  const body = kv([
    ["Cost", usage.estimated_cost_usd != null ? `$${esc(usage.estimated_cost_usd.toFixed(2))}${b.max_cost_usd != null ? ` of $${esc(b.max_cost_usd.toFixed(2))}` : ""}` : b.max_cost_usd != null ? `cap $${esc(b.max_cost_usd.toFixed(2))}` : ""],
    ["Model tokens", usage.model_tokens != null ? esc(usage.model_tokens.toLocaleString("en")) : ""],
    ["Wall clock cap", b.max_wall_seconds != null ? `${esc(Math.round(b.max_wall_seconds / 60))} min` : ""],
    ["Diagnosis attempts", b.max_diagnosis_attempts != null ? `max ${esc(b.max_diagnosis_attempts)}` : ""],
    ["Patch attempts", b.max_patch_attempts != null ? `max ${esc(b.max_patch_attempts)}` : ""],
    ["Sandbox timeout", b.sandbox_http_timeout_seconds != null ? `${esc(b.sandbox_http_timeout_seconds)} s` : ""],
    ["Deadline", b.deadline_at ? when(b.deadline_at) : ""],
  ]);
  return section("Budget & cost", "Caps captured at run start", body);
}

function errorsSection(run) {
  const errors = run.errors || [];
  if (!errors.length) return "";
  const list = errors.map((e) => `<li><div class="rd-row">${chip(e.code, "bad")}${e.node ? `<span class="rd-meta">${esc(label(e.node))}</span>` : ""}${e.retryable ? chip("retryable") : ""}</div><p>${esc(e.message)}</p></li>`).join("");
  return section("Errors", `${errors.length} recorded`, `<ul class="rd-list">${list}</ul>`);
}

const OUTCOMES = { accepted: "Accepted", edited: "Edited", rejected: "Rejected", merged: "Merged", closed_unmerged: "Closed unmerged", deploy_succeeded: "Deploy succeeded", deploy_failed: "Deploy failed", other: "Note" };

// What people told Raphael about this run (verb=feedback and escalation notes), oldest first.
function feedbackSection(run) {
  const entries = run.feedback_history || [];
  if (!entries.length) return "";
  const row = (e) => `<li><span class="rd-meta">${when(e.recorded_at)}</span><div><b>${esc(OUTCOMES[e.outcome] || label(e.outcome))}</b>${e.actor ? ` <span class="rd-meta">${esc(e.actor)}</span>` : ""}${e.notes ? `<p>${esc(e.notes)}</p>` : ""}</div></li>`;
  return section("Feedback", `${entries.length} response${entries.length === 1 ? "" : "s"}`, `<ol class="rd-timeline">${entries.map(row).join("")}</ol>`);
}

function auditSection(run) {
  const events = run.audit_events || [];
  if (!events.length) return "";
  const row = (e) => `<li><span class="rd-meta">${when(e.at)}</span><div><b>${esc(label(e.node || e.stage))}</b> ${esc(label(e.event || ""))}${e.detail ? `<p>${esc(e.detail)}</p>` : ""}</div></li>`;
  const recent = events.slice(-8);
  const older = events.slice(0, -8);
  return section("Audit timeline", `${events.length} event${events.length === 1 ? "" : "s"}`, `${older.length ? `<details class="rd-more"><summary>${older.length} earlier events</summary><ol class="rd-timeline">${older.map(row).join("")}</ol></details>` : ""}<ol class="rd-timeline">${recent.map(row).join("")}</ol>`);
}

export function renderRunSections(run, extra = {}) {
  const escalated = ["escalated", "failed_closed"].includes(run.status);
  const sections = [
    pipelineSection(run),
    escalated ? escalationSection(run) : "",
    contextSection(run),
    signatureSection(run),
    evidenceSection(run),
    diagnosisSection(run),
    modelSection(run),
    localizationSection(run),
    sandboxSection(run),
    patchSection(run),
    policySection(run),
    validationSection(run),
    publishSection(run) || extra.delivery || "",
    escalated ? "" : escalationSection(run),
    budgetSection(run),
    errorsSection(run),
    feedbackSection(run),
    auditSection(run),
  ].filter(Boolean);
  return sections.map((s) => typeof s === "string" ? s : `<section class="detail-section rd-section"><div class="detail-section-title">${s.mark}<div><h3>${esc(s.title)}</h3><p>${esc(s.subtitle)}</p></div></div>${s.body}</section>`).join("");
}
