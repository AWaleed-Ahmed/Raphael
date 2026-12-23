import "./styles.css";
import { createDetailCache, detailKey } from "./run-detail.js";
import { renderRunSections } from "./run-detail-sections.js";
import "./run-detail.css";
import { createTooltips, loadCollapsed, saveCollapsed } from "./sidebar.js";
import { createProfileMenu, demoMetrics } from "./profile-menu.js";
import { feedMarkup, listsMarkup, LISTS, LIST_ROWS, nothingNeedsYou, storyFeed, GROUPS, deliveries, deliveryFacts, deliveryNote, group, groupRuns, groupCounts, groupIcon, groupPills, inIgnis, parseView, reviewNote, shortCount, stageName, symbol, viewHash } from "./overview.js";
import { autoRange, demoHistory, healthBody, healthCard, healthSeries, mountHealth, RANGES } from "./deploy-health.js";
import { playSampleRun } from "./sample-run.js";
import { createIntegrations } from "./integrations.js";
import "./integrations.css";
import "./settings.css";
import { deriveSetup, helmCommand, installationSettingsUrl, setupView } from "./onboarding.js";
import "./onboarding.css";
import { loadErrorCard, noRunsBanner, staleNote } from "./live-states.js";
import { bindCreateRun, createRunModal } from "./create-run.js";
import { deriveWatch, watchMarkup } from "./watch-state.js";
import { resolveMode, runsFailed, runsLoaded } from "./mode.js";
import { DEMO_IDENTITY, TENANT_KEY, applyTenantSwitch, identityView, pickTenant, roleAllows, userInitials } from "./session.js";
import { actionBarMarkup, actionErrorMessage, copyText, deliveryPatch, dryRunNoticeMarkup, NO_FIX_NOTE, parseRetryAfter } from "./run-actions.js";
import { metricsStrip } from "./metrics.js";
import { PAGE_SIZE, STATUS_OPTIONS, appendRuns, filtersActive, footerNote, matchesFilters, runsQuery, searchRuns } from "./runs-list.js";
import { deleteReady, deleteSummary, demoVerdict, fetchSafety, fetchWebhookToken, settingsView } from "./settings.js";
import { groupOf } from "./overview.js";
import { runsNews, setTabBadge } from "./tab-badge.js";

const { apiBase: API_BASE, demo: DEMO } = resolveMode(import.meta.env);

const mockRuns = [
  {
    run_id: "run-kgroot-7f31",
    status: "failed_closed",
    repository: { owner: "acme-platform", name: "kgroot-test-app" },
    commit_sha: "efad08bdabbabf95322b5cf0caf54b26e0e9bb7a",
    created_at: "2026-08-17T08:02:00Z",
    updated_at: "2026-08-17T08:07:14Z",
    terminal_reason: "validation_failed",
    failure_class: "service_port_mismatch",
    trigger_kind: "github_workflow_run",
  },
  {
    run_id: "run-checkout-4a12",
    status: "success_draft_pr_ready",
    repository: { owner: "northstar", name: "checkout" },
    commit_sha: "a5d9c13b2e4f8a77",
    created_at: "2026-08-17T07:44:00Z",
    updated_at: "2026-08-17T07:51:40Z",
    terminal_reason: null,
    failure_class: "probe_misconfiguration",
    trigger_kind: "github_check_run",
    pull_request_url: "https://github.com/northstar/checkout/pull/184",
  },
  {
    run_id: "run-benchmark-91c8",
    status: "escalated",
    repository: { owner: "acme-platform", name: "benchmark-ai" },
    commit_sha: "c698d93541edbd5a455f7ae1fdee89a00c548921",
    created_at: "2026-08-17T06:18:00Z",
    updated_at: "2026-08-17T06:29:05Z",
    terminal_reason: "human_requested",
    failure_class: "invalid_missing_config",
    trigger_kind: "datadog_alert",
  },
  {
    run_id: "run-dashboard-2b8e",
    status: "running",
    repository: { owner: "volcano-sh", name: "dashboard" },
    commit_sha: "2d6be1818c1fedc2e621c6632e272fc066ae6e1d",
    created_at: "2026-08-17T05:56:00Z",
    updated_at: "2026-08-17T06:01:18Z",
    terminal_reason: null,
    failure_class: "latency_regression",
    trigger_kind: "prometheus_alert",
  },
  {
    run_id: "run-inventory-0c44",
    status: "success_fix_proposed",
    repository: { owner: "northstar", name: "inventory" },
    commit_sha: "8c340a1d90bb21ee",
    created_at: "2026-08-16T22:10:00Z",
    updated_at: "2026-08-16T22:21:32Z",
    terminal_reason: null,
    failure_class: "invalid_missing_config",
    trigger_kind: "cloudwatch_alarm",
  },
];

const mockDetails = {
  "run-kgroot-7f31": {
    ...mockRuns[0],
    current_node: "validate",
    attempt_count: { diagnosis: 1, patch: 2 },
    trigger: { kind: "github_workflow_run", event_id: "gh-wr-88412", received_at: "2026-08-17T08:02:00Z" },
    target_environment: "staging",
    failure_fingerprint: "fp:9b1e4c:service_port_mismatch",
    correlation: { namespace: "payments", workload: "payment-service", workflow_name: "deploy-staging", check_name: null, deployment_config_path: "kubernetes/payment-service.yaml" },
    affected_resources: [{ kind: "Service", name: "payment-service", namespace: "payments" }, { kind: "Deployment", name: "payment-service", namespace: "payments" }],
    diagnosis: {
      classification: { category: "supported", failure_class: "service_port_mismatch", blocked_reason: null },
      hypotheses: [
        { hypothesis_id: "hyp-01", rank: 1, statement: "Service targetPort 8081 does not match containerPort 8080", confidence: 0.94, failure_class: "service_port_mismatch", supporting_evidence_ids: ["ev-k8s-1", "ev-manifest-1"], contradicting_evidence_ids: [], candidate_fix_hint: "set service.spec.ports[0].targetPort to 8080" },
        { hypothesis_id: "hyp-02", rank: 2, statement: "NetworkPolicy blocks ingress to payment-service", confidence: 0.21, failure_class: "deployment_regression", supporting_evidence_ids: ["ev-k8s-1"], contradicting_evidence_ids: ["ev-pod-1"], candidate_fix_hint: null },
      ],
      selected_hypothesis_id: "hyp-01",
      confidence: 0.94,
      confidence_threshold: 0.7,
      analyzer: { name: "manifest_service_port", mode: "deterministic", version: "0.2.0" },
      summary: "payment-service targets port 8081 while its container listens on 8080.",
      diagnosed_at: "2026-08-17T08:03:02Z",
    },
    failure_signature: {
      key: "service_port_mismatch:payment-service:8081",
      class: "service_port_mismatch",
      confidence: 0.9,
      normalized: { reason: "TargetPortMismatch", resource_kind: "Service", resource_name: "payment-service", target_port: 8081, container_ports: [8080, 5432, 6379] },
    },
    redaction_report: { items_redacted: 1, notes: ["DATABASE_URL masked in container log"] },
    evidence: [
      { evidence_id: "ev-k8s-1", kind: "k8s_event", source: { system: "kubernetes", ref: "event/payment-service" }, summary: "Connection refused", content_excerpt: "dial tcp 10.0.4.17:8081: connect: connection refused", redacted: false, provenance: { collector: "evidence.k8s_events", query: "involvedObject.name=payment-service" }, collected_at: "2026-08-17T08:02:31Z" },
      { evidence_id: "ev-pod-1", kind: "pod_status", source: { system: "kubernetes", ref: "pod/payment-service-6c7c4d" }, summary: "Workload running", content_excerpt: "payment-service-6c7c4d phase=Running ready=1/1", redacted: false, provenance: { collector: "evidence.pod_status" }, collected_at: "2026-08-17T08:02:33Z" },
      { evidence_id: "ev-log-1", kind: "container_log", source: { system: "kubernetes", ref: "pod/payment-service-6c7c4d/app" }, summary: "App listening on 8080", content_excerpt: "INFO listening on :8080\nINFO db connected url=[REDACTED]", redacted: true, redaction_notes: ["DATABASE_URL"], provenance: { collector: "evidence.container_logs", query: "tail=200" }, collected_at: "2026-08-17T08:02:35Z" },
      { evidence_id: "ev-manifest-1", kind: "manifest", source: { system: "git", ref: "kubernetes/payment-service.yaml@efad08b", url: "https://github.com/acme-platform/kgroot-test-app/blob/efad08bdabbabf95322b5cf0caf54b26e0e9bb7a/kubernetes/payment-service.yaml" }, summary: "Deployment manifest", content_excerpt: "ports:\n  - port: 80\n    targetPort: 8081", redacted: false, provenance: { collector: "evidence.git_manifest" }, collected_at: "2026-08-17T08:02:40Z" },
    ],
    fault_candidates: [{ path: "kubernetes/payment-service.yaml", line: 31, symbol: "spec.ports[0].targetPort", score: 0.91, mapping_methods: ["deployment_diff", "log_template"], candidate_type: "kubernetes_manifest", state: "localized" }],
    sandbox_id: "sb-kgroot-7f31",
    sandbox_backend: "kubectl",
    sandbox_mode: "live",
    reproduction_result: { reproduced: true, matched_expected: true, signature_key: "service_port_mismatch:payment-service:8081", artifact_ids: ["art-obs-7f31"], message: "connection refused reproduced in sandbox" },
    active_patch_id: "patch-2",
    candidate_patches: [
      { patch_id: "patch-1", attempt: 1, hypothesis_id: "hyp-01", files: [{ path: "kubernetes/payment-service.yaml", action: "modify", unified_diff_hunk: "@@ -29,4 +29,4 @@ spec:\n   ports:\n     - port: 80\n-      targetPort: 8081\n+      targetPort: \"http\"\n" }], rationale: { summary: "Point the Service at the named container port.", risk_notes: "Named port must exist on every container.", rollback_notes: "Revert kubernetes/payment-service.yaml." }, policy_status: "rejected", policy_violations: [{ rule: "named_port_unresolved", message: "Container does not declare a port named http", path: "kubernetes/payment-service.yaml" }], created_at: "2026-08-17T08:04:10Z" },
      { patch_id: "patch-2", attempt: 2, hypothesis_id: "hyp-01", files: [{ path: "kubernetes/payment-service.yaml", action: "modify", unified_diff_hunk: "@@ -29,4 +29,4 @@ spec:\n   ports:\n     - port: 80\n-      targetPort: 8081\n+      targetPort: 8080\n" }], rationale: { summary: "Align Service targetPort with containerPort 8080.", risk_notes: "Manifest-only change within allowlisted paths.", rollback_notes: "Revert kubernetes/payment-service.yaml to efad08b." }, policy_status: "allowed", policy_violations: [], created_at: "2026-08-17T08:05:02Z" },
    ],
    policy_decisions: [
      { rule: "patch_allowlist_and_secrets", decision: "deny", message: "patch-1 rejected: named port unresolved", at: "2026-08-17T08:04:12Z" },
      { rule: "patch_allowlist_and_secrets", decision: "allow", message: "patch-2 allowed", at: "2026-08-17T08:05:04Z" },
    ],
    validation_results: [{ sandbox_id: "sb-kgroot-7f31", passed: false, fail_closed: false, full_validation: false, before_signature_key: "service_port_mismatch:payment-service:8081", after_signature_key: "service_port_mismatch:payment-service:8081", checks: [{ name: "rollout", kind: "rollout", status: "passed", mandatory: true, duration_ms: 8200 }, { name: "signature_compare", kind: "signature_compare", status: "failed", mandatory: true, duration_ms: 40, message: "Failure signature remained after the candidate run." }] }],
    model_results: {
      failure_classifier: { failure_class: "service_port_mismatch", confidence: 0.742042, rule_based: true },
      incident_similarity: { results: [{ incident_id: "incident-1744", similarity: 0.266545, successful_fix_template: "align_container_port" }] },
      trace_anomaly: { is_anomaly: true, anomaly_probability: 0.993241, rule_evidence: "explicit_error_span_or_status" },
      patch_selector: { policy_allowed: true, safe_template: "fix_service_target_port", requires_sandbox_validation: true },
    },
    budget_snapshot: { max_wall_seconds: 1800, max_diagnosis_attempts: 2, max_patch_attempts: 3, max_cost_usd: 1.5, deadline_at: "2026-08-17T08:32:00Z", sandbox_http_timeout_seconds: 180 },
    token_and_cost_usage: { model_tokens: 0, estimated_cost_usd: 0 },
    errors: [{ code: "validation_failed", message: "signature_compare failed for patch-2; failing closed.", retryable: true, node: "validate" }],
    audit_events: [
      { at: "2026-08-17T08:02:02Z", node: "ingest", event: "normalized", detail: "fingerprint created" },
      { at: "2026-08-17T08:02:40Z", node: "evidence", event: "collected", detail: "n=4, 1 redacted" },
      { at: "2026-08-17T08:03:02Z", node: "diagnose", event: "selected", detail: "hyp-01 confidence=0.94" },
      { at: "2026-08-17T08:03:11Z", node: "localize", event: "ranked", detail: "1 source candidate ranked" },
      { at: "2026-08-17T08:04:12Z", node: "patch", event: "policy_denied", detail: "patch-1 named_port_unresolved" },
      { at: "2026-08-17T08:05:04Z", node: "patch", event: "policy_allowed", detail: "patch-2" },
      { at: "2026-08-17T08:05:56Z", node: "validate", event: "failed", detail: "signature_compare failed" },
    ],
  },
  "run-checkout-4a12": {
    ...mockRuns[1],
    current_node: "publish_or_escalate",
    attempt_count: { diagnosis: 1, patch: 1 },
    trigger: { kind: "github_check_run", event_id: "gh-cr-55120", received_at: "2026-08-17T07:44:00Z" },
    target_environment: "preview",
    correlation: { namespace: "checkout", workload: "checkout-api", check_name: "deploy / preview" },
    diagnosis: { classification: { category: "supported", failure_class: "probe_misconfiguration" }, hypotheses: [{ hypothesis_id: "hyp-probe", rank: 1, statement: "readinessProbe path /ready has no matching route; the app serves /healthz", confidence: 0.91, failure_class: "probe_misconfiguration", supporting_evidence_ids: ["ev-probe-1", "ev-diff-1"], contradicting_evidence_ids: [], candidate_fix_hint: "set readinessProbe.httpGet.path to /healthz" }], selected_hypothesis_id: "hyp-probe", confidence: 0.91, confidence_threshold: 0.7, analyzer: { name: "llm_diagnosis", mode: "llm", version: "2026.08" }, summary: "The readiness probe path changed without a matching application route." },
    failure_signature: { key: "probe_404_path:checkout-api:/ready", class: "probe_misconfiguration", confidence: 0.95, normalized: { reason: "ReadinessProbeHTTPError", resource_kind: "Deployment", resource_name: "checkout-api" } },
    evidence: [{ evidence_id: "ev-probe-1", kind: "k8s_event", source: { system: "kubernetes", ref: "event/checkout-api" }, summary: "Probe returned 404", content_excerpt: "Readiness probe failed: HTTP probe failed with statuscode: 404 (GET /ready)", redacted: false, provenance: { collector: "evidence.k8s_events" } }, { evidence_id: "ev-diff-1", kind: "commit_diff", source: { system: "git", ref: "a5d9c13" }, summary: "Changed hunk", content_excerpt: "deploy/deployment.yaml: readinessProbe.httpGet.path /healthz -> /ready", redacted: false, provenance: { collector: "evidence.commit_diff" } }],
    fault_candidates: [{ path: "deploy/deployment.yaml", line: 42, symbol: "readinessProbe.httpGet.path", score: 0.96, mapping_methods: ["deployment_diff", "trace_divergence"], candidate_type: "kubernetes_manifest", state: "confirmed_fix" }],
    sandbox_id: "sb-checkout-4a12",
    sandbox_backend: "kubectl",
    sandbox_mode: "live",
    reproduction_result: { reproduced: true, matched_expected: true, signature_key: "probe_404_path:checkout-api:/ready", message: "bad signature reproduced" },
    active_patch_id: "patch-1",
    candidate_patches: [{ patch_id: "patch-1", attempt: 1, hypothesis_id: "hyp-probe", files: [{ path: "deploy/deployment.yaml", action: "modify", unified_diff_hunk: "@@ -40,7 +40,7 @@ spec:\n           readinessProbe:\n             httpGet:\n-              path: /ready\n+              path: /healthz\n               port: 8080\n             initialDelaySeconds: 5\n" }], rationale: { summary: "Restore the readiness probe path the app actually serves.", risk_notes: "Probe-only change; no traffic routing impact.", rollback_notes: "Revert deploy/deployment.yaml." }, policy_status: "allowed", policy_violations: [] }],
    policy_decisions: [{ rule: "patch_allowlist_and_secrets", decision: "allow", message: "manifest-only change", at: "2026-08-17T07:48:30Z" }],
    validation_results: [{ passed: true, full_validation: false, before_signature_key: "probe_404_path:checkout-api:/ready", after_signature_key: "healthy", checks: [{ name: "signature_compare", kind: "signature_compare", status: "passed", mandatory: true, duration_ms: 30, message: "Signature cleared." }, { name: "repeatability", kind: "health_http", status: "passed", mandatory: true, duration_ms: 9100, message: "3/3 repeat runs passed." }, { name: "fidelity", kind: "fidelity", status: "unavailable", duration_ms: 0, message: "Preview ingress not mirrored in sandbox." }] }],
    publish: { ok: true, mode: "live", delivery: "draft_pr", draft: true, result_id: "res-checkout-4a12", branch: "raphael/fix-probe-checkout-api", base_branch: "main", pull_request_url: "https://github.com/northstar/checkout/pull/184", pull_request_number: 184, title: "[Raphael] Fix readiness probe path for checkout-api", dry_run: false, idempotent_replay: false, error: null, committed_files: ["deploy/deployment.yaml"] },
    model_results: { failure_classifier: { failure_class: "probe_misconfiguration", confidence: 0.96, rule_based: true }, trace_anomaly: { is_anomaly: true, anomaly_probability: 0.998, rule_evidence: "error_status_vs_healthy_baseline" }, patch_selector: { policy_allowed: true, safe_template: "fix_probe_port_mismatch", requires_sandbox_validation: true } },
    budget_snapshot: { max_wall_seconds: 1800, max_diagnosis_attempts: 2, max_patch_attempts: 3, max_cost_usd: 1.5 },
    token_and_cost_usage: { model_tokens: 18240, estimated_cost_usd: 0.21 },
    audit_events: [{ at: "2026-08-17T07:44:02Z", node: "ingest", event: "accepted", detail: "GitHub check failure accepted" }, { at: "2026-08-17T07:45:10Z", node: "evidence", event: "collected", detail: "n=1" }, { at: "2026-08-17T07:46:05Z", node: "diagnose", event: "selected", detail: "hyp-probe confidence=0.91" }, { at: "2026-08-17T07:49:18Z", node: "reproduce", event: "reproduced", detail: "bad signature reproduced" }, { at: "2026-08-17T07:50:05Z", node: "patch", event: "policy_allowed", detail: "patch-1" }, { at: "2026-08-17T07:50:58Z", node: "validate", event: "passed", detail: "signature cleared" }, { at: "2026-08-17T07:51:40Z", node: "publish_or_escalate", event: "published", detail: "draft PR opened" }],
  },
  "run-benchmark-91c8": {
    ...mockRuns[2],
    current_node: "publish_or_escalate",
    attempt_count: { diagnosis: 2, patch: 0 },
    trigger: { kind: "datadog", event_id: "dd-alert-30981", received_at: "2026-08-17T06:18:00Z" },
    target_environment: "production",
    affected_resources: [{ kind: "Deployment", name: "executor", namespace: "benchmark" }, { kind: "ConfigMap", name: "outputs-infrastructure", namespace: "benchmark" }],
    diagnosis: { classification: { category: "supported", failure_class: "invalid_missing_config" }, hypotheses: [{ hypothesis_id: "hyp-cfg", rank: 1, statement: "executor reads availability_zones from outputs-infrastructure, which no longer has that key", confidence: 0.96, failure_class: "invalid_missing_config", supporting_evidence_ids: ["ev-cfg-1", "ev-cfg-2"], contradicting_evidence_ids: [] }], selected_hypothesis_id: "hyp-cfg", confidence: 0.96, confidence_threshold: 0.7, analyzer: { name: "manifest_configmap_ref", mode: "deterministic", version: "0.2.0" }, summary: "executor references availability_zones, which is missing from outputs-infrastructure." },
    failure_signature: { key: "missing_configmap_key:outputs-infrastructure:availability_zones", class: "invalid_missing_config", confidence: 0.95, normalized: { reason: "CreateContainerConfigError", resource_kind: "Deployment", resource_name: "executor" } },
    evidence: [{ evidence_id: "ev-cfg-1", kind: "k8s_event", source: { system: "kubernetes", ref: "event/executor" }, summary: "CreateContainerConfigError", content_excerpt: "Error: couldn't find key availability_zones in ConfigMap benchmark/outputs-infrastructure", redacted: false, provenance: { collector: "evidence.k8s_events" } }, { evidence_id: "ev-cfg-2", kind: "manifest", source: { system: "git", ref: "executor/deploy/base/config.yml" }, summary: "ConfigMap reference", content_excerpt: "valueFrom:\n  configMapKeyRef:\n    name: outputs-infrastructure\n    key: availability_zones", redacted: false, provenance: { collector: "evidence.git_manifest" } }],
    fault_candidates: [{ path: "executor/deploy/base/config.yml", line: 19, symbol: "configMapKeyRef.availability_zones", score: 0.88, mapping_methods: ["stack_trace", "deployment_diff"], candidate_type: "kubernetes_manifest", state: "causal" }],
    sandbox_mode: "skipped",
    candidate_patches: [],
    policy_decisions: [{ rule: "production_observe_only", decision: "escalate", message: "production target: no patch without a known value", at: "2026-08-17T06:24:10Z" }],
    validation_results: [],
    escalation_report: {
      reason_code: "patch_value_unavailable",
      summary: "The missing key is a real infrastructure output; Raphael cannot invent its value.",
      what_happened: "The executor Deployment failed with CreateContainerConfigError after outputs-infrastructure was regenerated without availability_zones.",
      evidence_ids: ["ev-cfg-1", "ev-cfg-2"],
      hypotheses_considered: [{ hypothesis_id: "hyp-cfg", statement: "availability_zones was dropped from the ConfigMap", confidence: 0.96 }],
      attempts: [{ kind: "reproduce", status: "skipped", detail: "production target is observe-only" }, { kind: "patch", status: "blocked", detail: "no source of truth for availability_zones" }],
      why_no_fix: "Restoring the key needs the real zone list from the infrastructure pipeline.",
      recommended_next_checks: ["Check the last terraform output run for outputs-infrastructure", "Confirm whether executor still needs availability_zones", "Re-run the infra pipeline, then retry this run"],
      escalated_at: "2026-08-17T06:29:05Z",
    },
    model_results: { failure_classifier: { failure_class: "invalid_missing_config", confidence: 0.747914, rule_based: true }, incident_similarity: { results: [{ incident_id: "incident-0579", similarity: 0.545231, successful_fix_template: "revert_configmap_entry" }] }, trace_anomaly: { is_anomaly: true, anomaly_probability: 0.993241, rule_evidence: "explicit_error_span_or_status" }, patch_selector: { policy_allowed: true, safe_template: "restore_configmap_key", requires_sandbox_validation: true } },
    audit_events: [{ at: "2026-08-17T06:18:02Z", node: "ingest", event: "normalized", detail: "Datadog alert normalized" }, { at: "2026-08-17T06:24:10Z", node: "diagnose", event: "human_review", detail: "human review requested" }, { at: "2026-08-17T06:29:05Z", node: "publish_or_escalate", event: "escalated", detail: "patch publication stopped" }],
  },
  "run-dashboard-2b8e": {
    ...mockRuns[3],
    current_node: "reproduce",
    attempt_count: { diagnosis: 1, patch: 0 },
    trigger: { kind: "alertmanager", received_at: "2026-08-17T05:56:00Z" },
    diagnosis: { classification: { category: "supported", failure_class: "deployment_regression" }, confidence: 0.82, confidence_threshold: 0.7, analyzer: { name: "trace_divergence", mode: "hybrid", version: "0.3.1" }, summary: "p95 latency is diverging from the healthy trace baseline." },
    failure_signature: { key: "trace_divergence:volcano-dashboard:list", class: "trace_divergence", confidence: 0.84, normalized: { reason: "LatencySLOBreach", resource_kind: "Deployment", resource_name: "volcano-dashboard" } },
    evidence: [{ evidence_id: "ev-trace-1", kind: "artifact", source: { system: "other", ref: "OpenTelemetry" }, summary: "First divergent span", content_excerpt: "dashboard.query p95 812ms vs baseline 244ms", redacted: false }, { evidence_id: "ev-metric-1", kind: "other", source: { system: "other", ref: "Prometheus" }, summary: "SLO breach", content_excerpt: "checkout_latency_p95 > 500ms for 8 minutes", redacted: false }],
    healthy_trace_comparisons: [{ healthy_trace_id: "baseline-0816", reasons: ["first_divergent_span", "latency_regression"] }],
    sandbox_mode: "recorded_stub",
    candidate_patches: [], validation_results: [], model_results: { trace_anomaly: { is_anomaly: true, anomaly_probability: 0.91, rule_evidence: "latency_vs_healthy_baseline" }, failure_classifier: { failure_class: "latency_regression", confidence: 0.82, rule_based: false } }, audit_events: [{ at: "2026-08-17T05:56:02Z", node: "ingest", event: "accepted", detail: "Prometheus alert accepted" }, { at: "2026-08-17T06:01:18Z", node: "evidence", event: "comparing", detail: "healthy trace comparison in progress" }],
  },
  "run-inventory-0c44": {
    ...mockRuns[4],
    current_node: "publish_or_escalate",
    attempt_count: { diagnosis: 1, patch: 1 },
    delivery_mode: "issue_snippet",
    issue_number: 412,
    issue_title: "inventory-worker crashloops after secret rotation",
    trigger: { kind: "cloudwatch", received_at: "2026-08-16T22:10:00Z" },
    diagnosis: { classification: { category: "supported", failure_class: "invalid_missing_config" }, confidence: 0.9, confidence_threshold: 0.7, analyzer: { name: "manifest_secret_ref", mode: "deterministic", version: "0.2.0" }, summary: "The inventory worker references a removed secret key." },
    failure_signature: { key: "missing_secret_key:inventory-db:password", class: "invalid_missing_config", confidence: 0.92, normalized: { reason: "SecretKeyNotFound", resource_kind: "Deployment", resource_name: "inventory-worker" } },
    evidence: [{ evidence_id: "ev-sec-1", kind: "k8s_event", source: { system: "kubernetes", ref: "event/inventory-worker" }, summary: "Secret key missing", content_excerpt: "secret inventory-db does not contain key password", redacted: true, redaction_notes: ["secret values never collected"] }, { evidence_id: "ev-diff-2", kind: "commit_diff", source: { system: "git", ref: "8c340a1" }, summary: "Changed deployment", content_excerpt: "deploy/inventory-worker.yaml: secretKeyRef.key password -> db_password", redacted: false }],
    secret_coverage: { format_version: 1, complete: true, truncated: false, references: [{ workload_kind: "Deployment", workload_name: "inventory-worker", namespace: "inventory", source: "secretKeyRef", optional: false, status: "missing" }] },
    fault_candidates: [{ path: "deploy/inventory-worker.yaml", line: 56, score: 0.93, mapping_methods: ["deployment_diff", "log_template"], candidate_type: "kubernetes_manifest", state: "confirmed_fix" }],
    sandbox_mode: "recorded_stub",
    candidate_patches: [{ patch_id: "patch-1", attempt: 1, files: [{ path: "deploy/inventory-worker.yaml", action: "modify" }], unified_diff: "--- a/deploy/inventory-worker.yaml\n+++ b/deploy/inventory-worker.yaml\n@@ -54,4 +54,4 @@\n             secretKeyRef:\n               name: inventory-db\n-              key: password\n+              key: db_password\n", rationale: { summary: "Point the worker at the rotated secret key.", risk_notes: "Assumes db_password holds the same credential.", rollback_notes: "Revert the key name." }, policy_status: "needs_human", policy_violations: [] }],
    validation_results: [{ passed: true, full_validation: true, before_signature_key: "missing_secret_key:inventory-db:password", after_signature_key: "healthy", checks: [{ name: "repeatability", kind: "health_http", status: "passed", mandatory: true, duration_ms: 7400, message: "3/3 repeat runs passed." }] }],
    publish: { ok: true, mode: "dry_run", delivery: "issue_snippet", dry_run: true, issue_number: 412, message: "Dry-run fix snippet prepared; no comment posted (RAPHAEL_PUBLISH_MODE!=live)", fix_snippet: "In deploy/inventory-worker.yaml set secretKeyRef.key to db_password.", idempotent_replay: false },
    model_results: { failure_classifier: { failure_class: "invalid_missing_config", confidence: 0.9, rule_based: true }, patch_selector: { policy_allowed: true, safe_template: "restore_configmap_key", requires_sandbox_validation: true } }, audit_events: [{ at: "2026-08-16T22:10:02Z", node: "ingest", event: "normalized", detail: "CloudWatch alarm normalized" }, { at: "2026-08-16T22:18:12Z", node: "validate", event: "passed", detail: "3 repeat runs passed" }, { at: "2026-08-16T22:21:32Z", node: "publish_or_escalate", event: "dry_run", detail: "issue fix snippet ready" }],
  },
};

// Integrations is a page of its own; every other hash belongs to the Overview and its groups.
// Setup is the first-run wizard; it is reachable from the sidebar until Ignis has checked in.
const PAGES = { "#integrations": "integrations", "#setup": "setup", "#settings": "settings" };
function viewOf(hash) { return PAGES[hash] || parseView(hash); }

const state = {
  // Only the explicit demo opt-in shows the samples; live mode starts empty and loads real runs.
  runs: DEMO ? [...mockRuns] : [],
  loadError: "",
  selectedRunId: "run-kgroot-7f31",
  filter: "all",
  query: "",
  loading: false,
  demoMode: DEMO,
  toast: null,
  sidebarCollapsed: loadCollapsed(),
  metrics: null,
  metricsError: "",
  // /v1/me payload; demo mode shows a labelled demo identity instead of a real user.
  me: DEMO ? DEMO_IDENTITY : null,
  tenantId: DEMO ? DEMO_IDENTITY.tenants[0].tenant_id : "",
  noInstallation: false,
  view: viewOf(window.location.hash),
  // Chart period; null lets the data pick one until the reader does.
  chartRange: null,
  chartTable: false,
  historyShown: false,
  // Recent runs: server filters, and the list once filtered or extended past the first page.
  runFilters: { repo: "", status: "" },
  runsCursor: null,
  recent: null,
  settings: { safety: null, token: null, deleting: null },
};

// The signed-in user as the shell shows it, from GET /v1/me (see ensureTenant).
const currentUser = () => identityView(state.me, currentTenant(), { demo: DEMO, formatDate });

function icon(name) {
  const paths = {
    user: '<circle cx="12" cy="8" r="4"/><path d="M4.5 20.5a7.5 7.5 0 0 1 15 0"/>',
    chart: '<path d="M5 20v-7m7 7V4m7 16v-11"/>',
    sliders: '<path d="M4 7h9m4 0h3M4 17h3m4 0h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
    help: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.3-1 .9-1 1.7M12 17h.01"/>',
    logout: '<path d="M10 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h4M15 8l4 4-4 4M19 12H9"/>',
    sidebar: '<rect x="3" y="4" width="18" height="16" rx="5"/><path d="M9.5 4v16"/>',
    grid: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
    activity: '<polyline points="3 12 7 12 10 4 14 20 17 12 21 12"/>',
    layers: '<path d="m12 3 9 5-9 5-9-5 9-5Z"/><path d="m3 12 9 5 9-5"/><path d="m3 16 9 5 9-5"/>',
    plug: '<path d="M9 7V3m6 4V3M6 7h12v4a6 6 0 0 1-12 0V7Zm6 10v4"/>',
    settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1-1.4 1.4-.1-.1a1.7 1.7 0 0 0-1.9-.3 1.7 1.7 0 0 0-1 1.6v.2h-2v-.2a1.7 1.7 0 0 0-1-1.6 1.7 1.7 0 0 0-1.9.3l-.1.1L9 17l.1-.1a1.7 1.7 0 0 0 .3-1.9 1.7 1.7 0 0 0-1.6-1H7v-2h.2a1.7 1.7 0 0 0 1.6-1 1.7 1.7 0 0 0-.3-1.9L8.4 9 9.8 7.6l.1.1a1.7 1.7 0 0 0 1.9.3 1.7 1.7 0 0 0 1-1.6V6h2v.2a1.7 1.7 0 0 0 1 1.6 1.7 1.7 0 0 0 1.9-.3l.1-.1L19.2 9l-.1.1a1.7 1.7 0 0 0-.3 1.9 1.7 1.7 0 0 0 1.6 1h.2v2h-.2a1.7 1.7 0 0 0-1.6 1Z"/>',
    copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 0 1 2-2h9"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    refresh: '<path d="M20 11a8 8 0 0 0-14.8-4L3 10m0-4v4h4M4 13a8 8 0 0 0 14.8 4L21 14m0 4v-4h-4"/>',
    arrow: '<path d="M5 12h14m-6-6 6 6-6 6"/>',
    check: '<path d="m5 12 4 4L19 6"/>',
    alert: '<path d="M10.3 3.8 2.2 18a2 2 0 0 0 1.7 3h16.2a2 2 0 0 0 1.7-3L13.7 3.8a2 2 0 0 0-3.4 0ZM12 9v4m0 4h.01"/>',
    search: '<circle cx="10.8" cy="10.8" r="6.8"/><path d="m16 16 5 5"/>',
    more: '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
    external: '<path d="M14 3h7v7M21 3l-9 9"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
  };
  return `<svg viewBox="0 0 24 24" aria-hidden="true">${paths[name] || paths.grid}</svg>`;
}

function esc(value) {
  return String(value ?? "").replace(/[&<>\"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[char]));
}

function formatDate(value) {
  return new Intl.DateTimeFormat("en", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }).format(new Date(value));
}

function relativeDate(value) {
  const mins = Math.max(1, Math.round((Date.now() - new Date(value).getTime()) / 60000));
  if (mins < 60) return `${mins}m ago`;
  if (mins < 1440) return `${Math.round(mins / 60)}h ago`;
  return `${Math.round(mins / 1440)}d ago`;
}

function label(value) {
  return String(value || "").replaceAll("_", " ").replace(/\b\w/g, (m) => m.toUpperCase());
}

function statusTone(status) {
  if (status?.startsWith("success")) return "success";
  if (status === "running" || status === "pending") return "running";
  if (status === "escalated") return "warning";
  if (status === "failed_closed") return "danger";
  return "muted";
}

const STATUS_NAMES = { success_draft_pr_ready: "Draft PR ready", success_fix_proposed: "Fix proposed", failed_closed: "Failed closed" };
const IGNIS_MARK = `<img class="ignis-mark" src="/brands/ignis-logo-white.png" alt="" aria-hidden="true">`;

function statusBadge(status) {
  return `<span class="status-badge ${statusTone(status)}"><span class="status-dot"></span>${esc(STATUS_NAMES[status] || label(status))}</span>`;
}

function initials(repo) {
  return (repo?.name || "R").slice(0, 2).toUpperCase();
}

// The Recent runs list: the first page of every run, or the server's answer once a filter is
// applied or more pages were loaded.
function recentRuns() { return state.recent ? state.recent.runs : state.runs; }
const recentCursor = () => (state.recent ? state.recent.cursor : state.runsCursor);

// The filters the server applies. Live consoles send the search box as `q`; demo mode has no server and searches its rows.
const serverFilters = () => ({ ...state.runFilters, q: state.demoMode ? "" : state.query });

function filteredRuns() {
  return searchRuns(recentRuns(), state.demoMode ? state.query : "").filter((run) => {
    const matchesFilter = state.filter === "all" || (state.filter === "active" ? ["running", "pending"].includes(run.status) : state.filter === "attention" ? ["failed_closed", "escalated"].includes(run.status) : run.status.startsWith("success"));
    return matchesFilter;
  });
}

function metrics() {
  return {
    active: state.runs.filter((r) => ["running", "pending"].includes(r.status)).length,
    recovered: state.runs.filter((r) => r.status.startsWith("success")).length,
    attention: state.runs.filter((r) => ["failed_closed", "escalated"].includes(r.status)).length,
  };
}


let renderedView = viewOf(window.location.hash);
let renderedDetail = null;
let renderedWatch = "";

const GROUP_ROWS = 20;
// Group pages have no back button, so the way back to Overview is this crumb (the only one phones keep).
const OVERVIEW_CRUMB = `<button type="button" class="crumb" data-open-view="overview">Overview</button>`;
const viewTitle = (view) => (view === "overview" ? "Overview" : group(view).title);

function breadcrumbs(view) {
  const trail = view === "overview" ? ["Overview"] : view === "integrations" ? ["Integrations"] : view === "setup" ? ["Setup"] : view === "settings" ? ["Settings"] : [OVERVIEW_CRUMB, viewTitle(view)];
  const last = trail.pop();
  return `<span>Workspace</span><b>/</b>${trail.map((item) => `${item}<b>/</b>`).join("")}<strong>${last}</strong>`;
}

// Live mode with nothing to list: show an honest error on failure, or keep the dashboard visible
// with a compact getting-started banner when there are no runs yet. Never substitute sample data.
function liveStateView(view, records, selected) {
  if (state.demoMode || state.noInstallation || view === "integrations" || view === "setup" || view === "settings" || state.loading) return "";
  if (state.runs.length) return state.loadError ? staleNote(state.loadError) + pageView(view, records, selected) : "";
  if (state.loadError) return loadErrorCard({ message: state.loadError, refreshIcon: icon("refresh") });
  const watch = watchState();
  if (watch) return watchMarkup(watch, { ago: relativeDate, actions: watchActions(watch), entering: view === renderedView && watch.kind !== renderedWatch });
  if (view === "overview" && (state.me || !PROXIED)) {
    const model = setupLive() ? setupModel() : null;
    return noRunsBanner({ appSlug: APP_SLUG, externalIcon: icon("external"), connectHref: model?.needed ? "#setup" : "#integrations", ignisConnected: Boolean(model?.polled), appInstalled: Boolean(model?.hasTenant) }) + overviewView(records);
  }
  return "";
}

function pageView(view, records, selected) {
  if (view === "overview") return overviewView(records);
  if (view === "settings") return settingsPage();
  if (view === "setup") return setupPage();
  if (view !== "integrations") return groupView(view, records, selected);
  // When the runs could not be loaded, source activity is unknown.
  return integrations.view({ runs: state.runs, loading: state.loading, unavailable: Boolean(state.loadError), capped: isCapped(), ago: relativeDate });
}

// Full run records the console already holds: the samples, or those fetched for the detail panel.
// The runs the console knows: the first page plus anything Recent runs filtered or paged in.
function knownRuns() {
  if (!state.recent?.runs?.length) return state.runs;
  const seen = new Set(state.runs.map((run) => run.run_id));
  return [...state.runs, ...state.recent.runs.filter((run) => !seen.has(run.run_id))];
}

function loadedRecords() {
  return Object.fromEntries(knownRuns().flatMap((run) => {
    const record = state.demoMode ? mockDetails[run.run_id] : detailCache.get(detailKey(run.run_id, run.updated_at));
    return record ? [[run.run_id, { ...record, status: run.status }]] : [];
  }));
}

// Inside one group the detail panel follows that group's runs.
function keepSelectionInView(view, records) {
  if (["overview", "recent", "integrations", "setup", "settings"].includes(view)) return;
  const runs = groupRuns(view, state.runs, records);
  if (runs.length && !runs.some((run) => run.run_id === state.selectedRunId)) state.selectedRunId = runs[0].run_id;
}

// The chart plots what the runs record. Demo mode adds a generated year behind the samples.
function healthData(range = state.chartRange) {
  const newest = Math.max(...state.runs.map((run) => Date.parse(run.created_at)).filter(Number.isFinite));
  const demo = state.demoMode && Number.isFinite(newest);
  const runs = demo ? [...demoHistory(newest), ...state.runs] : state.runs;
  const end = demo ? newest : Date.now();
  const chosen = range || autoRange(runs, end);
  return { range: chosen, series: healthSeries(runs, chosen, end), demo, loading: state.loading && !state.runs.length };
}

// Live list rows are summaries. The Overview needs the full record of each run it lists
// (for its stage) and of the latest few (for History); the detail cache keeps them.
function loadOverviewRecords(records) {
  const latest = [...state.runs].sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at)).slice(0, 6);
  return loadRecords(new Set([...latest, ...LISTS.flatMap((list) => groupRuns(list.id, state.runs, records).slice(0, LIST_ROWS))]));
}

// Fetch the full records of these runs once each, then render; true while any is on its way.
function loadRecords(wanted) {
  if (state.demoMode) return false;
  const started = [];
  let pending = false;
  for (const run of wanted) {
    const status = detailCache.status(detailKey(run.run_id, run.updated_at));
    if (status === "idle") started.push(detailCache.load(run.run_id, run.updated_at));
    pending ||= status === "idle" || status === "loading";
  }
  if (started.length) Promise.all(started).then(render);
  return pending;
}

function overviewView(records) {
  const calm = nothingNeedsYou({ runs: state.runs, capped: isCapped(), stale: Boolean(state.loadError) });
  const waiting = state.loading && !state.runs.length;
  const pending = loadOverviewRecords(records);
  // Only the first load holds History back; a refresh keeps what is already there.
  if (!state.runs.length) state.historyShown = false;
  const historyLoading = waiting || (pending && !state.historyShown);
  if (!historyLoading && state.runs.length) state.historyShown = true;
  return `<div class="welcome-row"><div><h1 tabindex="-1">Good morning${state.me ? `, ${esc(state.me.github_login)}` : ""}</h1><p class="lede">${calm ? "Nothing needs you right now." : "Here’s what Raphael is watching across your deployments."}</p></div>${investigateButton()}</div>
    ${metricsStrip({ ...metricsSource(), loading: state.loading || state.metricsLoading })}
    <div class="ov-grid"><div class="ov-main">${healthCard({ ...healthData(), tableOpen: state.chartTable })}${listsMarkup({ runs: state.runs, records, loading: state.loading, calm, ago: relativeDate })}${cappedNote()}</div>
    <aside class="ov-rail" aria-labelledby="history-title"><header class="ov-rail-head"><h2 id="history-title">History</h2><button type="button" class="ov-all" data-open-view="recent">View all →</button></header>${feedMarkup(historyLoading ? [] : storyFeed(state.runs, records), { runs: state.runs, loading: historyLoading })}</aside></div>`;
}

let disposeChart = () => {};

function mountChart() {
  disposeChart();
  const plot = document.querySelector(".hc-plot:not(.hc-empty)");
  const { series, range } = plot ? healthData() : { series: [] };
  disposeChart = mountHealth(plot, series, range);
  document.querySelector("details.hc-table")?.addEventListener("toggle", (event) => { state.chartTable = event.target.open; });
}

// Only the card's inside changes, so the tab underline can travel to the new period.
function setRange(button, animate) {
  if (!RANGES.some((item) => item.id === button.dataset.range)) return;
  state.chartRange = button.dataset.range;
  const tabs = button.closest(".range-tabs");
  tabs.classList.toggle("instant", !animate);
  tabs.style.setProperty("--at", RANGES.findIndex((item) => item.id === state.chartRange));
  tabs.querySelectorAll("[data-range]").forEach((tab) => tab.setAttribute("aria-pressed", String(tab === button)));
  document.querySelector(".health-body").innerHTML = healthBody({ ...healthData(), tableOpen: state.chartTable });
  mountChart();
}

function watchSampleRun() {
  const sample = mockRuns[1];
  const open = state.demoMode ? () => openRun({ dataset: { openRun: sample.run_id, runGroup: "review" } }, true) : null;
  playSampleRun(sample, mockDetails[sample.run_id], { onOpen: open, returnFocus: () => document.querySelector("#profile-trigger-side") });
}

// A group's own view: its runs beside the selected run's detail. The breadcrumb leads back.
function groupView(id, records, selected) {
  const meta = group(id);
  const runs = groupRuns(id, state.runs, records);
  const hasRuns = state.loading || (id === "recent" ? state.runs.length : runs.length);
  const right = id === "recent" ? investigateButton() : groupPills(id, runs, records, id === "safety" ? deliveryFacts(state.runs, records, publishModes()) : {});
  return `<div class="view-head"><div><h1 tabindex="-1">${meta.title}</h1><p class="lede">${meta.about}</p></div>${right}</div>${id === "recent" ? "" : cappedNote()}
    <div class="content-grid ${hasRuns ? "" : "no-detail"}"><div class="group-column">${groupSection(id, records)}</div>${hasRuns ? `<aside class="detail-card" aria-label="Run detail">${detailPanel(selected)}</aside>` : ""}</div>`;
}

function groupSection(id, records) {
  const meta = group(id);
  const runs = groupRuns(id, state.runs, records);
  const listed = id === "recent" ? filteredRuns() : runs;
  // A long group stops at the cap, unless the run being read sits below it.
  const limit = id === "recent" || state.showAll || listed.findIndex((run) => run.run_id === state.selectedRunId) >= GROUP_ROWS ? Infinity : GROUP_ROWS;
  const more = listed.length > limit ? `<button type="button" class="more-button" data-action="show-all">Show all ${listed.length}</button>` : "";
  const rowNote = (run) => {
    if (id === "attention") {
      const reason = run.terminal_reason || records[run.run_id]?.terminal_reason;
      return esc(reason ? label(reason) : "No reason recorded");
    }
    const record = records[run.run_id];
    if (id === "progress") return `${inIgnis(record) ? IGNIS_MARK : ""}${esc(stageName(run, record))}`;
    if (id === "review") return esc(reviewNote(run, record));
    return inIgnis(record) ? `${IGNIS_MARK}In the Ignis sandbox` : "";
  };
  const emptyHint = { attention: "Escalated and failed-closed runs appear here when Raphael stops safely or asks for human sign-off.", progress: "Active investigations and sandbox reproductions appear here while Raphael works on a failed deploy.", review: "Validated fixes and draft pull requests appear here once Raphael finishes checking them." }[id] || "";
  // Only a full record says which stage a run is in.
  if (id === "progress") loadRecords(runs.filter((run) => run.status === "running").slice(0, limit));
  const body = id === "recent" ? recentCard(limit) : id === "safety" ? safetyCard(records, limit) : `<div class="runs-card">${runs.length ? runs.slice(0, limit).map((run) => runRow(run, rowNote(run))).join("") : emptyRuns(state.loading ? "Loading runs…" : meta.empty, state.loading ? "" : emptyHint)}</div>`;
  return `<section class="group-section" data-group="${id}" aria-label="${meta.title}">${body}${more}</section>`;
}

const emptyRuns = (title, hint = "") => `<div class="empty-state"><strong>${title}</strong>${hint ? `<span>${hint}</span>` : ""}</div>`;

function recentCard(limit) {
  if (state.loading && !state.runs.length) return `<div class="runs-card">${emptyRuns("Loading runs…")}</div>`;
  const recent = state.recent || {};
  const matches = filteredRuns();
  const runs = matches.slice(0, limit);
  const filtered = filtersActive(state.runFilters);
  const searching = Boolean(state.query.trim());
  const cursor = recentCursor();
  const total = state.demoMode ? state.runs.length : state.metrics?.runs_total;
  const statuses = STATUS_OPTIONS.map(([value, text]) => `<option value="${value}" ${state.runFilters.status === value ? "selected" : ""}>${text}</option>`).join("");
  const body = recent.loading ? emptyRuns("Loading runs…")
    : recent.error ? `<div class="empty-state" role="alert"><strong>Couldn’t load these runs</strong><span>${esc(recent.error)}</span><button type="button" class="outline-button small" data-action="apply-run-filters">${icon("refresh")} Try again</button></div>`
    : runs.length ? runs.map((run) => runRow(run)).join("")
    : `<div class="empty-state"><div>${icon("search")}</div><strong>${filtered || searching ? "No matching runs" : "No runs yet"}</strong><span>${filtered || searching ? "Try widening the repository, status, or search filters." : "Runs appear here as soon as a deploy fails on a watched repository."}</span></div>`;
  const more = cursor && !recent.loading && !recent.error ? `<button type="button" class="outline-button small" data-action="load-more" ${recent.loadingMore ? "disabled" : ""}>${recent.loadingMore ? "Loading…" : "Load more runs"}</button>` : "";
  const clear = filtered ? `<button type="button" class="link-button" data-action="clear-run-filters">Clear filters</button>` : "";
  return `<section class="runs-card"><div class="runs-toolbar"><div class="run-filters"><label class="filter-field">Repository<input id="run-repo" placeholder="owner/name or name" value="${esc(state.runFilters.repo)}" autocomplete="off" spellcheck="false"/></label><label class="filter-field">Status<select id="run-status">${statuses}</select></label>${clear}</div><label class="search-box">${icon("search")}<input id="run-search" placeholder="${state.demoMode ? "Search loaded runs" : "Search runs"}" aria-label="${state.demoMode ? "Search loaded runs" : "Search runs"}" value="${esc(state.query)}"/></label></div><div class="run-list">${body}</div><div class="table-footer"><span>${footerNote({ shown: runs.length, total, filtered: filtered || (searching && !state.demoMode), hasMore: Boolean(cursor), searching: searching && state.demoMode })}</span>${more}</div></section>`;
}

function safetyCard(records, limit) {
  const facts = deliveryFacts(state.runs, records, publishModes());
  const list = deliveries(state.runs, records);
  const sourceNote = facts.source && facts.source !== "All runs" ? `<p class="capped-note">Counted from ${esc(facts.source)}.</p>` : "";
  return `<div class="runs-card">${list.length ? list.slice(0, limit).map((item) => runRow(item.run, esc(deliveryNote(item)))).join("") : emptyRuns(state.loading ? "Loading runs…" : facts.total ? "No delivery records loaded yet" : "No deliveries recorded yet", state.demoMode || state.loading || !state.runs.length ? "" : "Open a run to load its delivery record.")}</div>${sourceNote}`;
}

// /v1/metrics counts every run; demo mode counts the sample records instead.
const publishModes = () => (state.demoMode ? null : state.metrics?.publish_modes || null);
const isCapped = () => !state.demoMode && state.runs.length >= 100;
const cappedNote = () => (isCapped() ? `<p class="capped-note">Counts cover the 100 most recent runs.</p>` : "");
const investigateButton = (classes = "primary-button") => `<button class="${classes}" data-action="new-run" ${hasRole("producer") ? "" : `disabled title="Starting an investigation needs the producer or operator role"`}>${icon("plus")} Investigate a deploy</button>`;


// Pointer clicks animate the new view in; keyboard and browser history switch at once.
function openView(view, animate) {
  if (view === state.view) { document.querySelector(".main-content").scrollTo({ top: 0 }); return; }
  state.animateView = animate;
  window.location.hash = view === "integrations" ? "#integrations" : view === "setup" ? "#setup" : view === "settings" ? "#settings" : viewHash(view);
}

window.addEventListener("hashchange", () => {
  const next = viewOf(window.location.hash);
  if (next === state.view) return;
  // Replacing the shell drops focus; someone navigating from the sidebar stays there.
  const fromNav = Boolean(document.activeElement?.closest(".nav"));
  if (next !== "settings") state.settings.token = null;
  state.view = next;
  state.showAll = false;
  // Its badges are about now, so opening the page asks again rather than showing an old list.
  if (next === "integrations" && integrations.state.status === "ready") integrations.load({ quiet: true });
  render();
  state.animateView = false;
  document.querySelector(".main-content").scrollTop = 0;
  const target = fromNav ? document.querySelector(`.nav [data-open-view="${next}"]`) : document.querySelector(".view-head h1, .welcome-row h1, .watch h1");
  target?.focus({ preventScroll: true });
  // Opened for one run: on one column its detail is below the list, so bring it up.
  if (state.revealRun && window.matchMedia("(max-width: 1100px)").matches) document.querySelector(".detail-card")?.scrollIntoView({ block: "start" });
  state.revealRun = false;
});

// A run opened from the Overview shows in its group, with nothing filtering it out.
function openRun(button, animate) {
  state.selectedRunId = button.dataset.openRun;
  state.filter = "all";
  state.query = "";
  state.revealRun = true;
  openView(button.dataset.runGroup, animate);
}

function selectRun(row) {
  const section = row.closest("[data-group]")?.dataset.group;
  state.selectedRunId = row.dataset.runId;
  render();
  // Rendering replaced the row: give focus back, and on one column bring the detail into view.
  document.querySelector(`[data-group="${section}"] [data-run-id="${CSS.escape(state.selectedRunId)}"]`)?.focus({ preventScroll: true });
  if (window.matchMedia("(max-width: 1100px)").matches) document.querySelector(".detail-card")?.scrollIntoView({ block: "start" });
}

function render() {
  const view = state.view;
  const records = loadedRecords();
  keepSelectionInView(view, records);
  const selected = group(view) ? selectedDetail() : null;
  const user = currentUser();
  const entering = view !== renderedView;
  const scrolled = [".sidebar", ".main-content", ...(renderedDetail === state.selectedRunId ? [".detail-card"] : [])].map((selector) => [selector, document.querySelector(selector)?.scrollTop || 0]);
  tooltips.hide();
  disposeChart();
  document.querySelector("#app").innerHTML = `
    <div class="app-shell ${state.sidebarCollapsed ? "nav-collapsed" : ""}">
      <aside class="sidebar" id="sidebar">
        <div class="brand"><img class="brand-mark" src="/brands/raphael-white.svg" alt="" aria-hidden="true"><div class="brand-text"><strong>raphael</strong><span>deployment intelligence</span></div><button type="button" class="icon-button sidebar-toggle" id="sidebar-toggle" aria-label="Toggle sidebar" aria-controls="sidebar" aria-expanded="${!state.sidebarCollapsed}" data-tip="${toggleTip()}" data-tip-always>${icon("sidebar")}</button></div>
        ${workspaceSwitcher()}
        <nav class="nav"><div class="nav-label">Workspace</div>${overviewNav(view, records)}${navItem("Integrations", "plug", "", "integrations", view)}${setupNav(view)}${navItem("Settings", "settings", "", "settings", view)}</nav>
        <div class="sidebar-footer"><button type="button" class="user-row" id="profile-trigger-side" popovertarget="profile-menu" aria-haspopup="dialog" aria-expanded="false" aria-label="Profile: ${esc(user.name)}" data-tip="${esc(user.name)}"><span class="user-avatar" aria-hidden="true">${esc(user.initials)}</span><span class="user-text"><strong>${esc(user.name)}</strong><span title="${esc([user.role, user.session].filter(Boolean).join(" · "))}">${esc(user.role)}</span></span><span class="chevron" aria-hidden="true">⌄</span></button></div>
      </aside>
      <main class="main-content ${state.noInstallation ? "no-installation" : ""}" tabindex="-1">
        <header class="topbar"><div class="breadcrumbs">${breadcrumbs(view)}</div><div class="topbar-actions"><button class="icon-button" title="Refresh" data-action="refresh">${icon("refresh")}</button><button type="button" class="topbar-avatar" id="profile-trigger-top" popovertarget="profile-menu" data-placement="below" aria-haspopup="dialog" aria-expanded="false" aria-label="Profile: ${esc(user.name)}">${esc(user.initials)}</button></div></header>
        ${state.noInstallation ? setupScreen() : ""}<section class="page-content">
          <div class="overview-view ${entering && state.animateView ? "view-enter" : ""}">${liveStateView(view, records, selected) || pageView(view, records, selected)}</div>
        </section>
      </main>
    </div>
    ${state.toast ? `<div class="toast ${state.toast.kind}" role="${state.toast.kind === "error" ? "alert" : "status"}"><span>${state.toast.kind === "success" ? icon("check") : icon("alert")}</span>${esc(state.toast.message)}</div>` : ""}
    <div id="modal-root"></div>
  `;
  for (const [selector, top] of scrolled) { const node = document.querySelector(selector); if (node) node.scrollTop = top; }
  renderedView = view;
  renderedWatch = document.querySelector("[data-watch]")?.dataset.watch || "";
  renderedDetail = state.selectedRunId;
  // The page scrolls inside <main>; keep it focused so arrow and page keys still work.
  if (document.activeElement === document.body) document.querySelector(".main-content").focus({ preventScroll: true });
  bindEvents();
  expireToast();
  if (view === "settings") { bindSettings(); ensureSettings(); }
  if (view === "integrations") { integrations.bind(document.querySelector(".main-content")); integrations.ensureLoaded(); }
  if (setupShown()) { bindSetup(document.querySelector(".main-content")); if (setupLive()) ensureRepositories(); }
  if (renderedWatch) ensureRepositories();
  if (view !== "integrations" && !DEMO && PROXIED && state.tenantId) integrations.ensureLoaded();
  offerSetup();
  mountChart();
  profileMenu.sync();
}

const toggleTip = () => (state.sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar");

// Toggles classes in place: a re-render would replace the nodes and skip the width transition.
function toggleSidebar(button) {
  state.sidebarCollapsed = !state.sidebarCollapsed;
  saveCollapsed(state.sidebarCollapsed);
  document.querySelector(".app-shell").classList.toggle("nav-collapsed", state.sidebarCollapsed);
  button.setAttribute("aria-expanded", String(!state.sidebarCollapsed));
  button.dataset.tip = toggleTip();
  tooltips.hide();
}

// Demo values come from the sample runs; live values from GET /v1/metrics.
function metricsSource() {
  if (state.demoMode) {
    const records = state.runs.map((run) => mockDetails[run.run_id]).filter(Boolean);
    return { metrics: demoMetrics(state.runs, records) };
  }
  return { metrics: state.metrics, error: state.metricsError };
}
const usageData = metricsSource;

async function loadMetrics() {
  if (state.demoMode) return;
  state.metricsLoading = true;
  try { state.metrics = await request("/v1/metrics"); state.metricsError = ""; }
  catch (error) { state.metricsError = error.message || "request failed"; }
  state.metricsLoading = false;
  profileMenu.refresh();
  if (state.view === "overview") repaintOverview();
  else if (state.view === "safety") render();
}

// Live mode: the list rows are summaries, so fetch the full record for the
// selected run (cached per run id + updated_at). Demo mode reads the mocks.
const detailCache = createDetailCache((runId) => request(`/v1/runs/${encodeURIComponent(runId)}`));

function selectedDetail() {
  if (state.demoMode) return mockDetails[state.selectedRunId] || state.runs.find((run) => run.run_id === state.selectedRunId) || mockDetails[mockRuns[0].run_id];
  const summary = knownRuns().find((run) => run.run_id === state.selectedRunId) || state.runs[0];
  if (!summary) return null;
  state.selectedRunId = summary.run_id;
  const key = detailKey(summary.run_id, summary.updated_at);
  const status = detailCache.status(key);
  if (status === "ready") return detailCache.get(key);
  if (status === "idle") detailCache.load(summary.run_id, summary.updated_at).then(render);
  return { ...summary, detail_state: status === "error" ? "error" : "loading", detail_error: detailCache.error(key)?.message };
}

function detailLoadNotice(run) {
  if (run.detail_state === "error") return `<div class="detail-section"><div class="validation-row failed"><span>${icon("alert")}</span><div><strong>Could not load the run record</strong><p>${esc(run.detail_error || "Request failed")}</p></div><button class="outline-button small" data-detail-reload="${esc(run.run_id)}">${icon("refresh")} Try again</button></div></div>`;
  return `<div class="detail-section"><div class="validation-pending"><span class="pulse"></span><div><strong>Loading run record</strong><p>Fetching evidence, diagnosis, patches, and audit events.</p></div></div></div>`;
}

function navItem(text, iconName, count = "", target = "", view = "") { const open = target && target === view; return `<button type="button" class="nav-item ${open ? "active" : ""}" data-nav="${text}" ${target ? `data-open-view="${target}"` : ""} ${open ? `aria-current="page"` : ""} data-tip="${text}${count ? ` · ${count}` : ""}" aria-label="${text}${count ? `, ${count}` : ""}">${icon(iconName)}<span>${text}</span>${count ? `<em>${shortCount(count)}</em>` : ""}</button>`; }

// Overview and, nested under it, one entry per group with its count where there is a real one.
function overviewNav(view, records) {
  const counts = groupCounts({ runs: state.runs, records, loading: state.loading, capped: isCapped(), publishModes: publishModes() });
  const item = (id, text, mark, count, classes = "") => `<button type="button" class="nav-item ${classes} ${view === id ? "active" : ""}" data-open-view="${id}" ${view === id ? `aria-current="page"` : ""} data-tip="${text}${count ? ` · ${count}` : ""}" aria-label="${text}${count ? `, ${count}` : ""}">${mark}<span>${text}</span>${count ? `<em class="${count === "0" ? "zero" : ""}">${shortCount(count)}</em>` : ""}</button>`;
  return `${item("overview", "Overview", icon("grid"), null, group(view) ? "parent" : "")}<div class="nav-sub" role="group" aria-label="Overview groups">${GROUPS.map((meta) => item(meta.id, meta.title, groupIcon(meta), counts[meta.id], "nav-child")).join("")}</div>`;
}
function filterTab(value, text, count) { return `<button class="filter-tab ${state.filter === value ? "active" : ""}" data-filter="${value}">${text}<span>${count}</span></button>`; }

function runRow(run, note = "") {
  const selected = state.selectedRunId === run.run_id;
  return `<button class="run-row ${selected ? "selected" : ""}" data-run-id="${esc(run.run_id)}"><div class="repo-avatar ${statusTone(run.status)}">${initials(run.repository)}</div><div class="run-main"><div class="run-title"><strong title="${esc(run.repository.owner)}/${esc(run.repository.name)}">${esc(run.repository.owner)}/${esc(run.repository.name)}</strong>${statusBadge(run.status)}</div><div class="run-meta"><span>${esc(run.failure_class ? label(run.failure_class) : "No failure detected")}</span><span class="dot-separator">·</span><span>${relativeDate(run.updated_at)}</span></div>${note ? `<div class="run-note">${note}</div>` : ""}</div><div class="run-trigger">${esc(label(run.trigger_kind))}</div><div class="row-arrow">${icon("arrow")}</div></button>`;
}

function detailPanel(run) {
  if (!run) return `<div class="detail-empty">Select a run to inspect its evidence.</div>`;
  return `<div class="detail-header"><div><h2>${esc(run.repository.owner)}/${esc(run.repository.name)}</h2><p class="detail-id">${esc(run.run_id)} <span>·</span> ${esc(run.commit_sha.slice(0, 12))}</p></div><button class="icon-button">${icon("more")}</button></div>${actionBarMarkup(run, { operator: canOperate(), icons: { refresh: icon("refresh"), copy: icon("copy") }, workspace: currentTenant()?.github_login || "this workspace" })}<div class="detail-status-row"><div>${statusBadge(run.status)}</div><span>Updated ${formatDate(run.updated_at)}</span></div>${run.detail_state ? detailLoadNotice(run) : dryRunNoticeMarkup(run) + renderRunSections(run, { delivery: run.pull_request_url ? deliveryBlock(run) : "" })}<div class="detail-footer"><span>Created ${formatDate(run.created_at)}</span><button class="link-button">Open audit log ${icon("arrow")}</button></div>`;
}

function deliveryBlock(run) {
  const pr = run.pull_request_url;
  const patches = run.candidate_patches || [];
  if (!pr && !patches.length) return "";
  return `<div class="detail-section delivery-section"><div class="detail-section-title"><span class="number-badge">05</span><div><h3>Delivery</h3><p>${pr ? "Draft pull request ready for review" : "Candidate patch under review"}</p></div></div><div class="delivery-row"><div class="delivery-icon">${icon(pr ? "external" : "layers")}</div><div><strong>${pr ? "Draft PR opened" : `${patches.length} candidate patch${patches.length > 1 ? "es" : ""}`}</strong><p>${pr ? "Review the evidence matrix and rollback steps in GitHub." : `${esc(patches[0]?.path || "source candidate")} · score ${Math.round((patches[0]?.score || 0) * 100)}%`}</p></div>${pr ? `<a class="outline-button small" href="${esc(pr)}" target="_blank" rel="noreferrer">Review your fix ${icon("arrow")}</a>` : ""}</div></div>`;
}

function bindEvents() {
  document.querySelector("#sidebar-toggle")?.addEventListener("click", (event) => toggleSidebar(event.currentTarget));
  document.querySelectorAll("[data-run-id]").forEach((el) => el.addEventListener("click", () => selectRun(el)));
  document.querySelectorAll("[data-open-run]").forEach((el) => el.addEventListener("click", (event) => openRun(el, event.detail > 0)));
  document.querySelectorAll("[data-open-view]").forEach((el) => el.addEventListener("click", (event) => openView(el.dataset.openView, event.detail > 0)));
  document.querySelectorAll("[data-range]").forEach((el) => el.addEventListener("click", (event) => setRange(el, event.detail > 0)));
  document.querySelectorAll("[data-detail-reload]").forEach((el) => el.addEventListener("click", () => { const run = state.runs.find((item) => item.run_id === el.dataset.detailReload); detailCache.load(el.dataset.detailReload, run?.updated_at).then(render); render(); }));
  document.querySelectorAll("[data-filter]").forEach((el) => el.addEventListener("click", () => { state.filter = el.dataset.filter; render(); }));
  const search = document.querySelector("#run-search");
  if (search) search.addEventListener("input", (event) => {
    state.query = event.target.value; render();
    const input = document.querySelector("#run-search"); input?.focus(); input?.setSelectionRange(state.query.length, state.query.length);
    // Live consoles search on the server; wait for a pause in typing before asking.
    if (!state.demoMode) { window.clearTimeout(searchTimer); searchTimer = window.setTimeout(() => applyRunFilters("#run-search"), 300); }
  });
  document.querySelector("#run-repo")?.addEventListener("change", (event) => { state.runFilters.repo = event.target.value; applyRunFilters("#run-repo"); });
  document.querySelector("#run-status")?.addEventListener("change", (event) => { state.runFilters.status = event.target.value; applyRunFilters("#run-status"); });
  document.querySelectorAll("[data-action]").forEach((el) => el.addEventListener("click", () => handleAction(el.dataset.action, el.dataset.run)));
  document.querySelector("[data-tenant-select]")?.addEventListener("change", (event) => switchTenant(event.target.value));
}

let recentSeq = 0;
let searchTimer = 0;

// Fetch Recent runs from the server with the current filters, or the next page of them.
async function loadRecent(append = false) {
  const filters = serverFilters();
  if (state.demoMode) { state.recent = filtersActive(filters) ? { runs: state.runs.filter((run) => matchesFilters(run, filters)), cursor: null } : null; render(); return; }
  const base = state.recent || { runs: filtersActive(filters) ? [] : state.runs, cursor: state.runsCursor };
  if (append && !base.cursor) return;
  const mine = ++recentSeq;
  state.recent = append ? { ...base, loadingMore: true, error: "" } : { runs: [], cursor: null, loading: true };
  render();
  try {
    const page = await request(runsQuery(filters, append ? base.cursor : null));
    if (mine !== recentSeq) return;
    state.recent = { runs: append ? appendRuns(base.runs, page.runs || []) : page.runs || [], cursor: page.next_cursor || null };
  } catch (error) {
    if (mine !== recentSeq) return;
    state.recent = append ? { ...base, error: error.message || "Request failed" } : { runs: [], cursor: null, error: error.message || "Request failed" };
  }
  render();
}

// Back to the first page of every run, e.g. after a refresh, a tenant switch or cleared filters.
function clearRecent() { recentSeq += 1; state.recent = null; }
function resetRecent() { clearRecent(); state.runsCursor = null; }

async function applyRunFilters(focusSelector) {
  if (!filtersActive(serverFilters())) { recentSeq += 1; state.recent = null; render(); }
  else await loadRecent(false);
  const field = document.querySelector(focusSelector);
  field?.focus({ preventScroll: true });
  if (field?.setSelectionRange && field.type === "text") field.setSelectionRange(field.value.length, field.value.length);
}

async function handleAction(action, runId) {
  if (action === "load-more") return loadRecent(true);
  if (action === "apply-run-filters") return applyRunFilters("#run-repo");
  if (action === "clear-run-filters") { state.runFilters = { repo: "", status: "" }; return applyRunFilters("#run-repo"); }
  if (action === "reload-metrics") { await loadMetrics(); return render(); }
  if (action === "refresh") { if (state.view === "integrations") integrations.load(); return refreshRuns(); }
  if (action === "check-ignis") { integrations.load(); repaintOverview(); return document.querySelector("#watch-title")?.focus({ preventScroll: true }); }
  if (action === "show-all") { const shown = document.querySelectorAll(".group-section .run-row").length; state.showAll = true; render(); document.querySelectorAll(".group-section .run-row")[shown]?.focus({ preventScroll: true }); return; }
  if (action === "reload-session") return window.location.reload();
  if (action === "check-setup") return refreshSetup();
  if (action === "new-run") return openCreateModal();
  if (!runId) return;
  if (action === "feedback") return openFeedbackModal(runId);
  if (action === "copy-fix") return copyFix(runId);
  if (action === "cancel") return openCancelModal(runId);
  return runVerb(runId, action === "retry" ? "retry" : "escalate");
}

function toastError(error, verb) { state.toast = { kind: "error", message: actionErrorMessage(error, verb) }; render(); }

// Retry, hand to a person and cancel. A retry opens the run it started.
async function runVerb(runId, verb) {
  try {
    const response = await apiAction(runId, verb);
    await loadRuns(false);
    if (verb === "retry" && response?.result_run_id) showRun(response.result_run_id);
  } catch (error) { toastError(error, verb); }
}

// Open a run in the group that holds it, with nothing filtering it out.
function showRun(runId) {
  const run = knownRuns().find((item) => item.run_id === runId);
  state.filter = "all";
  state.query = "";
  state.runFilters = { repo: "", status: "" };
  clearRecent();
  state.selectedRunId = runId;
  state.revealRun = true;
  const view = run ? groupOf(run) : "recent";
  if (state.view === view) { render(); return; }
  openView(view, true);
}

// Success is said on the button that was pressed, for as long as it takes to read.
function confirmOn(selector, text) {
  const button = document.querySelector(selector);
  if (!button || button.dataset.confirming) return;
  const label = button.innerHTML;
  button.dataset.confirming = "true";
  button.setAttribute("aria-live", "polite");
  button.textContent = text;
  window.setTimeout(() => { button.innerHTML = label; delete button.dataset.confirming; }, 2000);
}

async function copyFix(runId) {
  const run = knownRuns().find((item) => item.run_id === runId);
  const record = state.demoMode ? mockDetails[runId] : detailCache.get(detailKey(runId, run?.updated_at));
  const fix = deliveryPatch(record);
  if (!fix) { state.toast = { kind: "error", message: NO_FIX_NOTE }; return render(); }
  const ok = await copyText(fix);
  if (ok) return confirmOn(`[data-action="copy-fix"][data-run="${CSS.escape(runId)}"]`, "Copied");
  state.toast = { kind: "error", message: "The browser blocked copying. Select the diff in the run and copy it by hand." };
  render();
}

function openCancelModal(runId) {
  document.querySelector("#modal-root").innerHTML = `<div class="modal-backdrop"><div class="modal" role="dialog" aria-modal="true" aria-labelledby="modal-title"><button class="modal-close" data-close aria-label="Close">×</button><h2 id="modal-title">Cancel this run?</h2><p class="modal-copy">Raphael stops investigating ${esc(runId)} and the run ends as cancelled. It can’t be resumed, but you can retry it afterwards as a new run.</p><div class="modal-actions"><button type="button" class="outline-button" data-close>Keep running</button><button type="button" class="primary-button" data-confirm-cancel>Cancel run</button></div></div></div>`;
  document.querySelectorAll("[data-close]").forEach((el) => el.addEventListener("click", closeModal));
  document.querySelector("[data-confirm-cancel]")?.addEventListener("click", () => { closeModal(); runVerb(runId, "cancel"); });
  document.querySelector("[data-confirm-cancel]")?.focus();
}

function openFeedbackModal(runId) {
  // A rating never merges or publishes, so a dry run must not read as shipping.
  const publish = loadedRecords()[runId]?.publish;
  const dry = publish && (publish.mode === "dry_run" || publish.dry_run);
  const choices = [["accepted", "check", dry ? "Looks right" : "Ship it"], ["edited", "sliders", "Right with edits"], ["rejected", "alert", "Not this one"]];
  document.querySelector("#modal-root").innerHTML = `<div class="modal-backdrop"><div class="modal" role="dialog" aria-modal="true" aria-labelledby="modal-title"><button class="modal-close" data-close aria-label="Close">×</button><h2 id="modal-title">How did this fix land?</h2><p class="modal-copy">Your verdict joins the audit trail and learning set. It doesn’t merge or publish anything.</p><div class="feedback-options">${choices.map(([value, name, text]) => `<button type="button" data-feedback="${value}" aria-pressed="false">${icon(name)}${text}</button>`).join("")}</div><textarea id="feedback-notes" aria-label="Notes for your team" placeholder="Optional notes for your team"></textarea><button class="primary-button full" data-submit-feedback="${esc(runId)}">Send verdict</button></div></div>`;
  document.querySelector("[data-close]")?.addEventListener("click", closeModal);
  document.querySelectorAll("[data-feedback]").forEach((button) => button.addEventListener("click", () => { document.querySelectorAll("[data-feedback]").forEach((b) => { b.classList.remove("selected"); b.setAttribute("aria-pressed", "false"); }); button.classList.add("selected"); button.setAttribute("aria-pressed", "true"); button.dataset.selected = "true"; }));
  document.querySelector("[data-submit-feedback]")?.addEventListener("click", async (event) => { const chosen = document.querySelector("[data-feedback].selected")?.dataset.feedback; if (!chosen) return; try { await apiAction(event.target.dataset.submitFeedback, "feedback", chosen, document.querySelector("#feedback-notes")?.value); closeModal(); confirmOn(`[data-action="feedback"][data-run="${CSS.escape(runId)}"]`, state.demoMode ? "Demo only: not sent" : "Verdict recorded"); } catch (error) { toastError(error, "feedback"); } });
}

function openCreateModal() {
  const root = document.querySelector("#modal-root");
  root.innerHTML = createRunModal({ demo: state.demoMode, arrowIcon: icon("arrow") });
  document.querySelector("[data-close]")?.addEventListener("click", closeModal);
  bindCreateRun(root, submitCreate);
}

async function submitCreate(target) {
  try { await apiCreate({ trigger_kind: "manual_ui", action_id: crypto.randomUUID(), ...target }); closeModal(); await loadRuns(false); } catch (error) { state.toast = { kind: "error", message: error.message }; render(); }
}

function closeModal() { document.querySelector("#modal-root").innerHTML = ""; }

// Behind the authenticated Next.js proxy (VITE_RAPHAEL_API_URL=/api/core) the browser
// never sees a token: the session lives in an HttpOnly cookie on this site.
const PROXIED = API_BASE.startsWith("/api/core");
let tenantReady = null;

function storedTenant() { try { return localStorage.getItem(TENANT_KEY) || ""; } catch { return ""; } }

// Validate the remembered tenant against /v1/me once per page load, so a stale
// choice cannot turn every request into a 401 and loop through sign-in.
async function ensureTenant() {
  if (!PROXIED) return;
  tenantReady ||= (async () => {
    const response = await fetch(`${API_BASE}/v1/me/`, { headers: { Accept: "application/json" } });
    if (response.status === 401) { window.location.assign("/auth/login/"); await new Promise(() => {}); }
    const me = await response.json().catch(() => ({}));
    // A core that is down or erroring is not "no installation": say so, and let a retry ask again.
    if (!response.ok) { tenantReady = null; throw new Error(me?.error?.message || `Core answered ${response.status}`); }
    const chosen = pickTenant(me.tenants, storedTenant());
    try { if (chosen) localStorage.setItem(TENANT_KEY, chosen); else localStorage.removeItem(TENANT_KEY); } catch {}
    state.me = me; state.tenantId = chosen; state.noInstallation = !chosen;
    profileMenu.setUser(currentUser());
    if (!chosen) throw new Error("No Raphael installation yet — install the GitHub App on an account or org first");
  })();
  return tenantReady;
}

// --- Session, identity and tenancy -------------------------------------------------
const APP_SLUG = import.meta.env.VITE_RAPHAEL_GITHUB_APP_SLUG || "";

function currentTenant() { return state.me?.tenants?.find((item) => item.tenant_id === state.tenantId) || null; }
// Before /v1/me answers behind the proxy nothing is allowed; a direct token deployment
// has no session to inspect, so the core's own role check is the only gate there.
function hasRole(needed) { return state.me ? roleAllows(currentTenant()?.role, needed) : !PROXIED; }
function canOperate() { return hasRole("operator"); }
function operatorOnly() { return canOperate() ? "" : `disabled title="Needs the operator role"`; }

function switchTenant(tenantId, from = "[data-tenant-select]") {
  if (!applyTenantSwitch({ state, cache: detailCache, storage: { setItem: (key, value) => localStorage.setItem(key, value) }, tenantId })) return;
  profileMenu.setUser(currentUser());
  integrations.reset(); resetRepositories();
  resetRecent();
  state.settings = { safety: null, token: null, deleting: null };
  // Re-rendering replaces the select; keep keyboard focus on it across the reload.
  const refocus = () => document.querySelector(from)?.focus({ preventScroll: true });
  loadRuns().then(refocus);
  refocus();
}

// The tenant picker is a native select laid over the slot, so it works the same
// on the open sidebar and the collapsed rail, by pointer and by keyboard.
function workspaceSwitcher() {
  const tenants = state.me?.tenants || [];
  const tenant = currentTenant();
  const name = tenant?.github_login || (PROXIED ? "No workspace" : "Agent workspace");
  const kind = DEMO ? "Demo workspace" : tenant?.account_type === "User" ? "Personal account" : tenant ? "Organization" : "Workspace";
  const picker = tenants.length > 1 ? `<select class="workspace-select" data-tenant-select aria-label="Switch workspace, current ${esc(name)}">${tenants.map((item) => `<option value="${esc(item.tenant_id)}" ${item.tenant_id === state.tenantId ? "selected" : ""}>${esc(item.github_login)} · ${esc(label(item.role))}</option>`).join("")}</select><span class="chevron" aria-hidden="true">⌄</span>` : "";
  return `<div class="workspace-switcher ${picker ? "can-switch" : ""}" data-tip="${esc(name)}${picker ? " · Switch workspace" : ""}"><div class="workspace-avatar" aria-hidden="true">${tenant || !PROXIED ? esc(userInitials(name).slice(0, 1)) : "–"}</div><div class="workspace-text"><small>${esc(kind)}</small><strong title="${esc(name)}">${esc(name)}</strong></div>${picker}</div>`;
}

// --- First-run setup --------------------------------------------------------------
// Public URL Ignis polls, which the browser cannot know (the core sits behind the proxy).
// A build can set VITE_RAPHAEL_DISPATCH_URL; otherwise the person fills it in on the page.
const setup = { dispatchUrl: String(import.meta.env.VITE_RAPHAEL_DISPATCH_URL || "").replace(/\/$/, ""), offered: false, timer: 0, checkedAt: 0 };

// The repositories the workspace selected on its installation (GET /v1/installation/repositories), read-only.
const repositories = { status: "idle", items: [], tenant: "" };
async function ensureRepositories() {
  if (!state.tenantId || (repositories.tenant === state.tenantId && repositories.status !== "idle")) return;
  repositories.tenant = state.tenantId; repositories.status = "loading";
  const mine = state.tenantId;
  try { const payload = await request("/v1/installation/repositories"); if (mine !== state.tenantId) return; repositories.items = payload.repositories || []; repositories.status = "ready"; } catch { if (mine !== state.tenantId) return; repositories.items = []; repositories.status = "error"; }
  if (setupShown()) render();
  else if (state.view === "overview") repaintOverview();
}
const resetRepositories = () => { repositories.status = "idle"; repositories.items = []; repositories.tenant = ""; };

const setupModel = () => deriveSetup({ me: state.me, tenantId: state.tenantId, connectors: integrations.state, repositories });
// Demo mode and direct-token builds have no sign-in or tenancy to walk through.
const setupLive = () => !DEMO && PROXIED;
const setupShown = () => setupLive() && (state.noInstallation || state.view === "setup");

function setupPage() {
  return setupView(setupModel(), { appSlug: APP_SLUG, dispatchUrl: setup.dispatchUrl, ago: relativeDate, icons: { check: icon("check"), external: icon("external") } });
}

// No workspace yet: the wizard replaces the old install screen, and the page behind it stays hidden.
function setupScreen() {
  return `<section class="page-content install-screen"><div class="overview-view">${setupPage()}</div></section>`;
}

// A "Finish setup" entry until Ignis has checked in; nothing at all for a working setup.
function setupNav(view) {
  if (!setupLive() || state.noInstallation) return "";
  const model = setupModel();
  return model.needed ? navItem("Finish setup", "check", `${model.done}/${model.steps.length}`, "setup", view) : "";
}

// The first time a signed-in user with no connector lands on an empty console, open the wizard once.
function offerSetup() {
  if (setup.offered || !setupLive() || state.noInstallation || !state.tenantId || state.view !== "overview" || state.loading) return;
  const model = setupModel();
  if (!model.known) return;
  setup.offered = true;
  if (model.needed && !state.runs.length && !state.loadError) { window.location.hash = "#setup"; }
}

function bindSetup(root) {
  root.querySelector("[data-setup-create]")?.addEventListener("click", () => integrations.openCreate());
  root.querySelector("[data-setup-reload]")?.addEventListener("click", () => { integrations.state.status = "idle"; integrations.ensureLoaded(); render(); });
  const url = root.querySelector("[data-setup-url]");
  // Typing updates the command in place; a re-render would drop the caret.
  url?.addEventListener("input", () => {
    setup.dispatchUrl = url.value.trim().replace(/\/$/, "");
    const code = root.querySelector(".ob-command code");
    if (code) code.textContent = helmCommand({ url: setup.dispatchUrl, tenantId: currentTenant()?.tenant_id });
  });
}

// Back on this tab after installing on GitHub: ask /v1/me again, and look for a first check-in.
async function refreshSetup() {
  if (!setupLive() || Date.now() - setup.checkedAt < 1500) return;
  setup.checkedAt = Date.now();
  if (state.noInstallation) {
    tenantReady = null;
    try { await ensureTenant(); } catch { /* still no installation: the wizard stays on step 1 */ }
    if (state.tenantId) { integrations.reset(); resetRepositories(); loadRuns(false); }
    render();
    return;
  }
  if (state.view === "setup" || state.view === "integrations") integrations.load({ quiet: true });
  refreshWatch();
}

// While the last step waits, ask the core for the connector list every few seconds.
function pollHeartbeat() {
  if (!setupLive() || document.visibilityState !== "visible" || state.view !== "setup" || !state.tenantId) return;
  if (setupModel().activeId === "wait") integrations.load({ quiet: true });
}
setup.timer = window.setInterval(pollHeartbeat, 4000);
window.addEventListener("focus", refreshSetup);
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") refreshSetup(); });

// --- Overview with no runs ("All clear") -------------------------------------------
// What the page may claim right now, or null when another view of the Overview applies.
function watchState() {
  if (!setupLive() || state.view !== "overview" || state.noInstallation || state.loading || state.loadError || state.runs.length || !state.me) return null;
  const watch = deriveWatch({ model: setupModel(), connectors: integrations.state });
  return watch.kind === "setup" ? null : watch;
}

function watchActions({ kind }) {
  const first = {
    quiet: `<a class="primary-button small" href="#integrations">Open Integrations</a>`,
    unknown: `<button type="button" class="primary-button small" data-action="check-ignis">${icon("refresh")} Try again</button>`,
    unwatched: `<a class="primary-button small" href="${esc(installationSettingsUrl(currentTenant()))}" target="_blank" rel="noreferrer">Choose repositories ${icon("external")}</a>`,
  }[kind] || "";
  return first + investigateButton("outline-button small");
}

// While the claim stays the same only its words change, in place: focus and open dialogs survive.
function repaintOverview() {
  const node = document.querySelector("[data-watch]");
  const watch = watchState();
  if (!node || watch?.kind !== node.dataset.watch) {
    // A dialog being filled in outlives the change; the next check repaints the page.
    if (node && document.querySelector("#modal-root")?.children.length) return;
    const focused = node?.contains(document.activeElement);
    render();
    if (focused) document.querySelector("#watch-title")?.focus({ preventScroll: true });
    return;
  }
  const next = document.createElement("template");
  next.innerHTML = watchMarkup(watch, { ago: relativeDate });
  const fresh = next.content.querySelectorAll("[data-watch-text]");
  node.querySelectorAll("[data-watch-text]").forEach((part, index) => { if (part.innerHTML !== fresh[index].innerHTML) part.innerHTML = fresh[index].innerHTML; });
}

// The page is a claim about now, so while it is on screen both halves are checked every minute.
const WATCH_REFRESH_MS = 60_000;
const watchCheck = { at: 0, misses: 0 };

async function refreshWatch() {
  const failed = Boolean(state.loadError);
  if (document.visibilityState !== "visible" || state.view !== "overview" || state.runs.length || state.loading) return;
  if (!document.querySelector("[data-watch]") && !(setupLive() && state.tenantId && failed)) return;
  // First drop a claim that expired while the tab was away, then ask.
  if (!failed) repaintOverview();
  if (Date.now() - watchCheck.at < WATCH_REFRESH_MS / 2) return;
  watchCheck.at = Date.now();
  await Promise.all([integrations.load({ quiet: true }), checkForRuns()]);
  if (state.view === "overview" && !(failed && state.loadError)) repaintOverview();
}

// One missed answer is a blip; a second means the console no longer knows.
async function checkForRuns() {
  const mine = state.tenantId;
  const current = () => mine === state.tenantId && !state.loading && !state.runs.length;
  try {
    const payload = await request("/v1/runs?limit=100");
    if (!current()) return;
    watchCheck.misses = 0;
    runsLoaded(state, payload.runs || []);
    state.runsCursor = payload.next_cursor || null;
  } catch (error) {
    if (current() && ++watchCheck.misses > 1) runsFailed(state, error);
  }
}

// Refreshing by hand keeps this page in place instead of flashing the dashboard's skeleton.
function refreshRuns() {
  const watching = Boolean(document.querySelector("[data-watch]"));
  if (watching) integrations.load({ quiet: true });
  return loadRuns(!watching);
}
window.setInterval(refreshWatch, WATCH_REFRESH_MS);

// While the tab is in the background, look for runs that started or ended and put a dot on its
// icon. An ended session waits for the person to come back instead of redirecting a hidden tab.
let backgroundCheck = false;
async function checkInBackground() {
  if (DEMO || !API_BASE || !document.hidden || backgroundCheck || state.loading || state.noInstallation) return;
  backgroundCheck = true;
  const mine = state.tenantId;
  try {
    const payload = await request("/v1/runs?limit=100", { background: true });
    if (mine !== state.tenantId || state.loading) return;
    const runs = payload.runs || [];
    // After a failed load there is nothing to compare with, so nothing counts as new.
    const news = !state.loadError && runsNews(state.runs, runs);
    if (!news && !state.loadError) return;
    runsLoaded(state, runs);
    state.runsCursor = payload.next_cursor || null;
    if (news && document.hidden) setTabBadge(true);
    // Leave a dialog, or a field being typed in, as it was.
    if (!document.querySelector("#modal-root")?.childElementCount && !document.activeElement?.matches("input, textarea, select")) render();
  } catch { /* the next check, or the person coming back, asks again */ } finally { backgroundCheck = false; }
}
window.setInterval(checkInBackground, WATCH_REFRESH_MS);
document.addEventListener("visibilitychange", () => { if (!document.hidden) setTabBadge(false); });

// The earlier, install-only screen. Superseded by the setup wizard above and kept for reference.
function installScreen() {
  const install = APP_SLUG ? `<a class="primary-button" href="https://github.com/apps/${encodeURIComponent(APP_SLUG)}/installations/new" target="_blank" rel="noreferrer">Install the GitHub App ${icon("external")}</a>` : "";
  return `<section class="page-content install-screen"><div class="install-card"><h1>Install Raphael on GitHub</h1><p class="lede">You're signed in as <strong>${esc(state.me?.github_login || "a GitHub user")}</strong>, but none of your GitHub accounts or organizations has the Raphael GitHub App yet.</p><ol class="install-steps"><li>Install the app on your account or on an organization you administer.</li><li>Pick the repositories Raphael may watch.</li><li>Come back and check again. Organization admins get the operator role; other members can view runs.</li></ol><div class="install-actions">${install}<button class="outline-button" data-action="reload-session">${icon("refresh")} Check again</button></div></div></section>`;
}

async function request(path, options = {}) {
  await ensureTenant();
  const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  if (PROXIED && storedTenant()) headers["X-Raphael-Tenant"] = storedTenant();
  // trailingSlash routing: add the slash here instead of paying a 308 redirect per call.
  const target = PROXIED ? path.replace(/^([^?]*?)\/?(\?|$)/, "$1/$2") : path;
  const response = await fetch(`${API_BASE}${target}`, { ...options, headers });
  if (PROXIED && response.status === 401 && !options.background) { window.location.assign("/auth/login/"); await new Promise(() => {}); }
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const failure = new Error(payload?.error?.message || payload?.message || `Request failed (${response.status})`);
    Object.assign(failure, { status: response.status, code: payload?.error?.code, payload, retryAfter: parseRetryAfter(response.headers.get("retry-after")) });
    throw failure;
  }
  return payload;
}

async function loadRuns(showLoading = true) {
  if (showLoading) { state.loading = true; render(); }
  if (DEMO) { state.loading = false; render(); return; }
  if (!API_BASE) { runsFailed(state, new Error("This console build has no core URL (VITE_RAPHAEL_API_URL).")); state.loading = false; render(); return; }
  try { const payload = await request("/v1/runs?limit=100"); runsLoaded(state, payload.runs || []); state.runsCursor = payload.next_cursor || null; if (filtersActive(serverFilters())) loadRecent(false); else state.recent = null; loadMetrics(); } catch (error) { if (state.noInstallation) { state.runs = []; state.loadError = ""; return; } runsFailed(state, error); if (["integrations", "setup", "settings"].includes(state.view)) state.toast = { kind: "error", message: "Couldn’t reach Raphael core" }; } finally { state.loading = false; render(); }
}

async function apiAction(runId, verb, outcome, notes) {
  if (DEMO) {
    const run = state.runs.find((item) => item.run_id === runId);
    if (run && verb === "escalate") run.status = "escalated";
    if (run && verb === "cancel") run.status = "cancelled";
    // A retry starts a new run and leaves the original as it was.
    if (run && verb === "retry") {
      const child = { ...run, run_id: `run-retry-${Math.random().toString(16).slice(2, 8)}`, status: "pending", parent_run_id: runId, created_at: new Date().toISOString(), updated_at: new Date().toISOString(), terminal_reason: null };
      state.runs.unshift(child);
      mockDetails[child.run_id] = { ...(mockDetails[runId] || run), ...child, publish: undefined };
      return { verb, source_run_id: runId, result_run_id: child.run_id, status: child.status };
    }
    return { verb, source_run_id: runId, result_run_id: runId, status: run?.status };
  }
  return request(`/v1/runs/${encodeURIComponent(runId)}/actions`, { method: "POST", body: JSON.stringify({ verb, action_id: crypto.randomUUID(), ...(outcome ? { outcome } : {}), ...(notes ? { notes } : {}) }) });
}

async function apiCreate(body) {
  if (DEMO) { const run = { run_id: `run-manual-${Math.random().toString(16).slice(2, 8)}`, status: "pending", repository: body.repository, commit_sha: body.commit_sha, created_at: new Date().toISOString(), updated_at: new Date().toISOString(), failure_class: null, trigger_kind: body.trigger_kind }; state.runs.unshift(run); mockDetails[run.run_id] = { ...run, diagnosis: {}, evidence: [], audit_events: [] }; state.selectedRunId = run.run_id; return run; }
  return request("/v1/runs", { method: "POST", body: JSON.stringify(body) });
}

// --- Settings page ----------------------------------------------------------------
function settingsPage() {
  return settingsView({ me: state.me, tenant: currentTenant(), tenants: state.me?.tenants || [], tenantId: state.tenantId, session: currentUser().session, operator: canOperate(), demo: state.demoMode, proxied: PROXIED, safety: state.settings.safety, token: state.settings.token, deleting: state.settings.deleting });
}

// Safety checks load once per visit; they are operator-only, so other roles never ask.
async function ensureSettings() {
  if (!canOperate() || state.settings.safety) return;
  state.settings.safety = { status: "loading" };
  const safety = state.demoMode ? { status: "ready", verdict: demoVerdict } : await fetchSafety(request);
  state.settings.safety = safety;
  if (state.view === "settings") render();
}

const errorText = (error) => (error?.status === 429 ? actionErrorMessage(error) : error?.message || "Request failed");

function bindSettings() {
  document.querySelector("[data-tenant-select-settings]")?.addEventListener("change", (event) => switchTenant(event.target.value, "[data-tenant-select-settings]"));
  document.querySelector("[data-settings-reload]")?.addEventListener("click", () => { state.settings.safety = null; render(); });
  document.querySelector("[data-settings-reveal-token]")?.addEventListener("click", async () => {
    state.settings.token = { status: "loading" };
    render();
    const result = state.demoMode ? { status: "ready", token: "demo-webhook-token" } : await fetchWebhookToken(request);
    state.settings.token = result.status === "ready" ? { ...result, shown: true } : result;
    if (state.view === "settings") render();
    document.querySelector("[data-settings-copy-token], [data-settings-reveal-token]")?.focus({ preventScroll: true });
  });
  document.querySelector("[data-settings-hide-token]")?.addEventListener("click", () => { state.settings.token = null; render(); document.querySelector("[data-settings-reveal-token]")?.focus({ preventScroll: true }); });
  document.querySelector("[data-settings-copy-token]")?.addEventListener("click", async () => {
    const ok = await copyText(state.settings.token?.token || "");
    if (ok) return confirmOn("[data-settings-copy-token]", "Copied");
    state.toast = { kind: "error", message: "The browser blocked copying. Select the token and copy it by hand." };
    render();
  });
  const confirm = document.querySelector("[data-delete-confirm]");
  confirm?.addEventListener("input", (event) => {
    state.settings.deleting = { typed: event.target.value };
    document.querySelector("[data-delete-submit]").disabled = !deleteReady(event.target.value, state.tenantId);
  });
  document.querySelector("[data-settings-delete]")?.addEventListener("submit", (event) => { event.preventDefault(); deleteWorkspaceData(); });
}

async function deleteWorkspaceData() {
  const typed = state.settings.deleting?.typed || "";
  if (!deleteReady(typed, state.tenantId)) return;
  state.settings.deleting = { typed, busy: true };
  render();
  try {
    if (state.demoMode) { state.settings.deleting = null; return render(); }
    const result = await request("/v1/tenant", { method: "DELETE", body: JSON.stringify({ confirm: state.tenantId }) });
    state.toast = { kind: "success", message: `Deleted: ${deleteSummary(result)}. Signing you out.` };
    render();
    // The core ended this workspace's sessions; clear the cookie here and go to the front page.
    await fetch("/auth/logout/", { method: "POST" }).catch(() => {});
    window.location.assign("/");
  } catch (error) {
    state.settings.deleting = { typed, error: errorText(error) };
    render();
  }
}

let toastTimer = 0;
let toastShown = null;
// A message stays long enough to read, then goes; errors stay longer.
function expireToast() {
  if (!state.toast || toastShown === state.toast) return;
  toastShown = state.toast;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { if (state.toast === toastShown) { state.toast = null; document.querySelector(".toast")?.remove(); } }, state.toast.kind === "error" ? 10000 : 5000);
}

window.addEventListener("keydown", (event) => { if (event.key === "Escape") closeModal(); });
const tooltips = createTooltips();
const integrations = createIntegrations({ request, demo: DEMO, canOperate, workspace: () => currentTenant()?.github_login || "this workspace", rerender: () => { if (state.view === "integrations" || setupShown()) render(); else if (state.view === "overview") repaintOverview(); }, command: ({ token }) => helmCommand({ url: setup.dispatchUrl, tenantId: currentTenant()?.tenant_id, token }) });
const profileMenu = createProfileMenu({
  user: currentUser(),
  // Logging out needs the proxy's session cookie; demo and direct-token builds have none.
  signOut: PROXIED,
  icons: { profile: icon("user"), usage: icon("chart"), personalize: icon("sliders"), settings: icon("settings"), help: icon("help"), logOut: icon("logout") },
  usage: usageData,
  onOpen: loadMetrics,
  onSampleRun: DEMO ? watchSampleRun : null,
});
render();
// Live mode: fetch real runs immediately instead of waiting for a manual refresh.
if (!DEMO) loadRuns();
