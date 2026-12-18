"""LangGraph nodes: ingest â†’ evidence â†’ diagnose â†’ reproduce â†’ patch â†’ validate â†’ publish."""

from __future__ import annotations

import logging
import json
import os
from pathlib import Path
from typing import Any, Literal

from raphael_agent.store import open_run_store
from raphael_agent.budgets import check_budgets
from raphael_agent.diagnosis import diagnose
from raphael_agent.evidence import collect_evidence
from raphael_agent.escalation_reasons import EscalationReason
from raphael_agent.escalation_validation import escalation_failure_updates, escalation_report_boundary
from raphael_agent.graph.state import RunState, append_audit, utc_now
from raphael_agent.patch import max_patch_attempts, propose_patch
from raphael_agent.patch.templates import TemplateRefusal
from raphael_agent.patch.image_provenance import resolve_approved_image_replacement
from raphael_agent.publish import publish
from raphael_agent.rules import load_or_derive_fix_rules
from raphael_agent.simulation_guard import ERROR_CODE as SIMULATION_ERROR, simulation_refusal
from raphael_agent.localization import (
    CandidateScorer,
    SupabaseCatalogError,
    SupabaseHealthyCatalogStore,
    compare_trace_to_healthy,
    extract_kubernetes_manifest_anchors,
    extract_route_to_handler_anchor,
    extract_stack_trace_anchors,
    extract_trace_divergence_anchor,
    build_dependency_graph,
    coverage_relevance,
    dependency_relevance,
    load_coverage,
    resolve_anchor,
)
from raphael_agent.localization.supabase_catalog import span_name
from raphael_agent.model_gateway import ModelGateway, model_error, model_influence_revoked
from raphael_agent.model_outputs import execution_source
from raphael_agent.sandbox_client import SandboxApiError, SandboxClient
from raphael_agent.sandbox_config import secret_fixture_args
from raphael_agent.schema_util import for_run_record_validation
from raphael_agent.secret_coverage import required_secret_gaps
from raphael_agent.store import RunStore
from raphael_agent.store.patch_content import without_patch_content
from raphael_agent.telemetry_supabase import record_run_outcome
from raphael_agent.validation import evaluate_validation_signals, rollout_resource

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
RECORDED = FIXTURES / "recorded_sandbox_responses.json"
REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SCENARIO = REPO_ROOT / "agent" / "fixtures" / "scenarios" / "probe_port_mismatch"

RouteAfterValidate = Literal["publish_or_escalate", "patch", "end_escalated"]


def _load_recorded() -> dict[str, Any]:
    return json.loads(RECORDED.read_text(encoding="utf-8"))


def _touch(state: RunState, node: str) -> dict[str, Any]:
    return {
        "current_node": node,
        "status": "running",
        "updated_at": utc_now(),
        "audit_events": append_audit(state, node, "enter"),
    }


def _escalation(
    state: RunState,
    *,
    reason_code: EscalationReason,
    summary: str,
    what_happened: str,
    why_no_fix: str,
    attempts: list[dict[str, Any]] | None = None,
    next_checks: list[str] | None = None,
) -> dict[str, Any]:
    diagnosis = state.get("diagnosis") or {}
    return {
        "reason_code": reason_code,
        "summary": summary,
        "what_happened": what_happened,
        "evidence_ids": [e["evidence_id"] for e in state.get("evidence") or []],
        "hypotheses_considered": [
            {
                "hypothesis_id": h["hypothesis_id"],
                "statement": h["statement"],
                "confidence": h["confidence"],
            }
            for h in diagnosis.get("hypotheses") or []
        ],
        "attempts": attempts or [],
        "why_no_fix": why_no_fix,
        "recommended_next_checks": next_checks
        or [
            "Review evidence_ids and hypothesis ranking",
            "Confirm failure class is in the supported set",
        ],
        "sandbox_id": state.get("sandbox_id"),
        "result_id": state.get("result_id"),
        "escalated_at": utc_now(),
    }


def _model_audit(state: RunState, node: str, capability: str, result: dict[str, Any] | None,
                 gateway: ModelGateway) -> list[dict[str, Any]]:
    source = execution_source(result, model_error(gateway))
    learned = bool((result or {}).get("learned_execution"))
    metadata = gateway.audit_metadata()
    if isinstance(metadata, dict):
        learned = bool(metadata.get("learned_execution", learned))
    return append_audit(state, node, "model_execution",
                        f"capability={capability} source={source} learned_execution={learned} "
                        + json.dumps(metadata if isinstance(metadata, dict) else {}, sort_keys=True))


def _budget_halt_updates(state: RunState, node: str) -> dict[str, Any] | None:
    """If a budget is exhausted, return state updates that stop the run (no publish)."""
    if model_influence_revoked(state):
        return {
            "current_node": node, "status": "failed_closed", "terminal_reason": "policy_blocked",
            "updated_at": utc_now(),
            "escalation_report": _escalation(
                state, reason_code="policy_blocked",
                summary="Local model admission was revoked",
                what_happened="A previously accepted prediction is no longer enabled",
                why_no_fix="Restart this incident with inference disabled before taking further action",
            ),
            "audit_events": append_audit(state, node, "model_stopped", "admission_revoked"),
        }
    halt = check_budgets(state, node=node)
    if halt is None:
        return None
    terminal = halt["terminal"]
    reason = halt["reason_code"]
    updates: dict[str, Any] = {
        "current_node": node,
        "status": terminal,
        "terminal_reason": reason,
        "updated_at": utc_now(),
        "escalation_report": _escalation(
            state,
            reason_code=reason,
            summary=f"Budget exhausted ({halt['kind']})",
            what_happened=halt["message"],
            why_no_fix="Attempt/time/cost budget exhausted â€” refuse speculative publish",
            attempts=[{"kind": "other", "status": "failed", "detail": halt["kind"]}],
            next_checks=[
                "Raise RAPHAEL_MAX_WALL_SECONDS / patch / diagnosis caps only if safe",
                "Inspect audit_events for the node that hit the budget",
            ],
        ),
        "errors": list(state.get("errors") or []) + [
            {
                "code": reason,
                "message": halt["message"],
                "retryable": False,
                "node": node,
            }
        ],
        "audit_events": append_audit(state, node, "budget_exhausted", halt["message"]),
    }
    return updates


def _simulation_refusal_updates(state: RunState, node: str, message: str) -> dict[str, Any]:
    """Fail closed: the production profile never records a simulated sandbox as having run."""
    return {
        "current_node": node,
        "status": "failed_closed",
        "terminal_reason": SIMULATION_ERROR,
        "updated_at": utc_now(),
        "escalation_report": _escalation(
            state,
            reason_code="policy_blocked",
            summary="Simulated sandbox refused",
            what_happened=message,
            why_no_fix="No real sandbox ran, so nothing was reproduced or validated",
            next_checks=["Connect an Ignis connector so a real sandbox runs this investigation"],
        ),
        "errors": list(state.get("errors") or []) + [
            {"code": SIMULATION_ERROR, "message": message, "retryable": False, "node": node}
        ],
        "validation_retryable": False,
        "audit_events": append_audit(state, node, SIMULATION_ERROR, message),
    }


@escalation_report_boundary
def node_ingest(state: RunState) -> dict[str, Any]:
    halt = _budget_halt_updates(state, "ingest")
    if halt:
        return halt
    updates = _touch(state, "ingest")
    detail = (
        f"fingerprint={state.get('failure_fingerprint')}"
        if state.get("failure_fingerprint")
        else "event accepted"
    )
    updates["audit_events"] = append_audit(
        {**state, **updates}, "ingest", "normalized", detail
    )
    return updates


@escalation_report_boundary
def node_evidence(state: RunState) -> dict[str, Any]:
    if state.get("status") in {"failed_closed", "escalated"}:
        return {"updated_at": utc_now()}
    halt = _budget_halt_updates(state, "evidence")
    if halt:
        return halt
    updates = _touch(state, "evidence")
    evidence = collect_evidence(state)
    updates["evidence"] = evidence
    updates["redaction_report"] = {
        "items_redacted": sum(1 for e in evidence if e.get("redacted")),
        "notes": ["collect_evidence applies redaction adapters"],
    }
    # The trace adapter consumes normalized runtime observations after evidence
    # collection. It never bypasses deterministic fingerprints or safety gates.
    gateway = ModelGateway()
    trace_prediction = gateway.trace_anomaly({**state, **updates})
    if trace_prediction is not None:
        model_results = dict(state.get("model_results") or {})
        model_results["trace_anomaly"] = trace_prediction
        updates["model_results"] = model_results
        trace_detail = (
            f"anomaly={trace_prediction.get('is_anomaly')} "
            f"abstained={trace_prediction.get('abstained', False)}"
        )
    else:
        trace_unavailable_reason = model_error(gateway) or "unknown"
        model_results = dict(state.get("model_results") or {})
        model_results["trace_anomaly"] = {"available": False, "reason": trace_unavailable_reason}
        updates["model_results"] = model_results
        trace_detail = f"model_unavailable={trace_unavailable_reason}"
    updates["audit_events"] = append_audit(
        {**state, **updates}, "evidence", "collected", f"n={len(evidence)}"
    )
    updates["audit_events"] = append_audit(
        {**state, **updates}, "evidence", "trace_model", trace_detail
    )
    updates["audit_events"] = _model_audit({**state, **updates}, "evidence", "trace_anomaly", trace_prediction, gateway)
    return updates


@escalation_report_boundary
def node_diagnose(state: RunState) -> dict[str, Any]:
    if state.get("status") in {"failed_closed", "escalated"}:
        return {"updated_at": utc_now()}
    halt = _budget_halt_updates(state, "diagnose")
    if halt:
        return halt
    updates = _touch(state, "diagnose")
    diagnosis = diagnose(state)
    model_results = dict(state.get("model_results") or {})
    # A deterministic safety stop is final, not a seed for model refinement.
    # Enforce this at the caller even if a gateway implementation changes.
    if (diagnosis.get("classification") or {}).get("category") != "blocked":
        coverage_halt = node_secret_coverage_gate({**state, **updates, "diagnosis": diagnosis})
        if coverage_halt:
            updates.update(coverage_halt)
            updates["diagnosis"] = diagnosis
            attempts = dict(state.get("attempt_count") or {"diagnosis": 0, "patch": 0})
            attempts["diagnosis"] = int(attempts.get("diagnosis", 0)) + 1
            updates["attempt_count"] = attempts
            return updates
        gateway = ModelGateway()
        model_prediction = gateway.classify_failure(state)
        diagnosis = gateway.merge_diagnosis(diagnosis, model_prediction, state)
        if model_prediction is not None:
            model_results["failure_classifier"] = model_prediction
        elif model_error(gateway):
            model_results["failure_classifier"] = {
                "available": False,
                "reason": model_error(gateway),
            }
        updates["audit_events"] = _model_audit({**state, **updates}, "diagnose", "failure_classifier", model_prediction, gateway)
    updates["model_results"] = model_results
    attempts = dict(state.get("attempt_count") or {"diagnosis": 0, "patch": 0})
    attempts["diagnosis"] = int(attempts.get("diagnosis", 0)) + 1
    updates["diagnosis"] = diagnosis
    updates["attempt_count"] = attempts
    # Re-check after increment (diagnosis attempt budget)
    post = check_budgets({**state, **updates}, node="diagnose")
    if post is not None:
        updates["status"] = post["terminal"]
        updates["terminal_reason"] = post["reason_code"]
        updates["escalation_report"] = _escalation(
            {**state, **updates},
            reason_code=post["reason_code"],
            summary=f"Budget exhausted ({post['kind']})",
            what_happened=post["message"],
            why_no_fix="Diagnosis attempt budget exhausted â€” refuse speculative publish",
            attempts=[{"kind": "other", "status": "failed", "detail": post["kind"]}],
        )
        updates["audit_events"] = append_audit(
            {**state, **updates}, "diagnose", "budget_exhausted", post["message"]
        )
        return updates
    updates["audit_events"] = append_audit(
        {**state, **updates},
        "diagnose",
        "ranked",
        f"selected={diagnosis.get('selected_hypothesis_id')} conf={diagnosis.get('confidence')}",
    )
    classification = diagnosis.get("classification") or {}
    conf = float(diagnosis.get("confidence") or 0)
    threshold = float(diagnosis.get("confidence_threshold") or 0.7)
    if classification.get("category") == "blocked":
        blocked_reason = str(classification.get("blocked_reason") or "blocked_category")
        updates["status"] = "escalated"
        # Keep the reason that caused the safety stop durable and operator-visible.
        # A generic terminal loses the distinction between a production-secret
        # dependency and privileged host access.
        updates["terminal_reason"] = blocked_reason
        updates["escalation_report"] = _escalation(
            {**state, **updates},
            reason_code=blocked_reason,
            summary="Diagnosis classified as blocked",
            what_happened=diagnosis.get("notes") or "blocked category",
            why_no_fix="Automatic fix not proposed for blocked failure classes",
            attempts=[{"kind": "other", "status": "blocked", "detail": blocked_reason}],
        )
    elif diagnosis.get("selected_hypothesis_id") is None or conf < threshold:
        updates["status"] = "escalated"
        updates["terminal_reason"] = "low_confidence"
        updates["escalation_report"] = _escalation(
            {**state, **updates},
            reason_code="low_confidence",
            summary="Diagnosis did not clear confidence gate",
            what_happened=diagnosis.get("notes") or "confidence below threshold",
            why_no_fix="Automatic fix not proposed after diagnosis gate",
            attempts=[{"kind": "other", "status": "blocked", "detail": "low_confidence"}],
        )
    if state.get("diagnosis_only"):
        updates["status"] = "escalated"
        updates["terminal_reason"] = "diagnosis_only"
        updates["escalation_report"] = _escalation(
            {**state, **updates},
            reason_code="diagnosis_only",
            summary="Manual diagnosis completed",
            what_happened=diagnosis.get("notes") or "Evidence was collected and diagnosis completed",
            why_no_fix="Diagnosis-only command does not generate patches or publish changes",
            attempts=[{"kind": "other", "status": "completed", "detail": "diagnosis_only"}],
        )
        updates["audit_events"] = append_audit(
            {**state, **updates}, "diagnose", "diagnosis_only", "stopped before reproduction/patch"
        )
    return updates


def _is_issue_route(state: RunState) -> bool:
    return (state.get("trigger") or {}).get("kind") == "github_issue" or state.get(
        "delivery_mode"
    ) == "issue_snippet"


def _ensure_fix_rules(state: RunState, updates: dict[str, Any]) -> dict[str, Any]:
    if state.get("fix_rules") or updates.get("fix_rules"):
        return updates
    workspace = state.get("workspace_path") or updates.get("workspace_path")
    rules = load_or_derive_fix_rules(workspace)
    updates["fix_rules"] = rules
    updates["audit_events"] = append_audit(
        {**state, **updates},
        updates.get("current_node") or "reproduce",
        "fix_rules",
        f"source={rules.get('source')}",
    )
    return updates


def _runtime_observation_from_signature(
    state: RunState, signature: dict[str, Any]
) -> dict[str, Any]:
    """Project provider-neutral sandbox fields into localization input.

    Sandbox signatures intentionally stay small and contract-stable. Any richer
    stack/span/source fields emitted by an adapter live under normalized.attributes;
    this projection lets the localization node consume them without depending on
    a specific APM provider or sandbox implementation.
    """
    observation = dict(state.get("runtime_observation") or {})
    normalized = signature.get("normalized") if isinstance(signature.get("normalized"), dict) else {}
    attributes = normalized.get("attributes") if isinstance(normalized.get("attributes"), dict) else {}
    for key in (
        "stack_trace", "exception.stacktrace", "span_sequence", "spans",
        "stack_fingerprint", "source_file", "source_line", "source_symbol",
        "route", "http_route", "service_name", "environment", "operation",
        "changed_diff_hunks",
    ):
        if key in attributes and key not in observation:
            observation[key] = attributes[key]
    if signature.get("class") and "failure_class" not in observation:
        observation["failure_class"] = signature["class"]
    if signature.get("key") and "normalized_stack_trace" not in observation:
        observation["normalized_stack_trace"] = signature["key"]
    if normalized:
        for key in ("reason", "message", "resource_kind", "resource_name", "container"):
            if key in normalized and key not in observation:
                observation[key] = normalized[key]
    return observation


@escalation_report_boundary
def node_reproduce(state: RunState) -> dict[str, Any]:
    if state.get("status") in {"failed_closed", "escalated"}:
        return {"updated_at": utc_now()}
    halt = _budget_halt_updates(state, "reproduce")
    if halt:
        return halt
    updates = _touch(state, "reproduce")
    updates = _ensure_fix_rules(state, updates)
    mode = state.get("sandbox_mode") or "skipped"
    refused = simulation_refusal(mode=mode, backend=state.get("sandbox_backend"))
    if refused:
        return _simulation_refusal_updates(state, "reproduce", refused)

    if mode == "recorded_stub":
        recorded = _load_recorded()
        create = recorded["create"]
        observe = recorded["observe_broken"]
        updates["sandbox_id"] = create["sandbox_id"]
        updates["sandbox_backend"] = create.get("cluster_backend")
        updates["failure_signature"] = observe["signature"]
        updates["runtime_observation"] = _runtime_observation_from_signature(
            state, observe["signature"]
        )
        updates["reproduction_result"] = {
            "reproduced": observe["signature"]["reproduced"],
            "matched_expected": observe.get("matched_expected"),
            "signature_key": observe["signature"]["key"],
            "artifact_ids": observe.get("artifact_ids") or [],
            "message": "recorded stub observe_failure",
        }
        updates["audit_events"] = append_audit(
            {**state, **updates}, "reproduce", "recorded_stub", create["sandbox_id"]
        )
        return updates

    if mode == "skipped" and _is_issue_route(state):
        # Issue path without live sandbox: still allow rules+model patch â†’ snippet.
        updates["reproduction_result"] = {
            "reproduced": True,
            "matched_expected": None,
            "signature_key": "issue_route_skipped_sandbox",
            "artifact_ids": [],
            "message": "issue route: sandbox skipped; clone/rules only",
        }
        updates["audit_events"] = append_audit(
            {**state, **updates}, "reproduce", "issue_skipped_sandbox", "ok"
        )
        return updates

    if mode != "live":
        updates["status"] = "failed_closed"
        updates["terminal_reason"] = "sandbox_mode_unsupported"
        updates["errors"] = list(state.get("errors") or []) + [
            {
                "code": "sandbox_mode_unsupported",
                "message": f"Unknown sandbox_mode={mode}",
                "retryable": False,
                "node": "reproduce",
            }
        ]
        return updates

    client = SandboxClient()
    workspace = state.get("workspace_path") or str(DEFAULT_SCENARIO)
    manifests = state.get("manifests") or {"type": "yaml", "path": "deploy/manifests"}
    try:
        created = client.create_sandbox(
            {
                "run_id": state["run_id"],
                "tenant_id": state["tenant_id"],
                "repository": {
                    "owner": state["repository"]["owner"],
                    "name": state["repository"]["name"],
                },
                "commit_sha": state["commit_sha"],
                "timeout_minutes": 20,
                **secret_fixture_args(),
            }
        )
        sandbox_id = created["sandbox_id"]
        updates["sandbox_id"] = sandbox_id
        updates["sandbox_backend"] = created.get("cluster_backend")
        deployed = client.deploy_revision(
            sandbox_id,
            {
                "repository_sha": state["commit_sha"],
                "workspace_path": workspace,
                "manifests": {
                    "type": manifests.get("type", "yaml"),
                    "path": manifests.get("path", "deploy/manifests"),
                },
                "wait_seconds": 5,
            },
        )
        fidelity = deployed.get("fidelity") or {}
        if isinstance(fidelity.get("secret_coverage"), dict):
            updates["secret_coverage"] = fidelity["secret_coverage"]
        observed = client.observe_failure(sandbox_id, {})
        updates["failure_signature"] = observed["signature"]
        updates["runtime_observation"] = _runtime_observation_from_signature(
            state, observed["signature"]
        )
        updates["reproduction_result"] = {
            "reproduced": bool(observed["signature"].get("reproduced")),
            "matched_expected": observed.get("matched_expected"),
            "signature_key": observed["signature"].get("key"),
            "artifact_ids": observed.get("artifact_ids") or [],
            "message": "live observe_failure",
        }
        updates["audit_events"] = append_audit(
            {**state, **updates},
            "reproduce",
            "observed",
            observed["signature"].get("key"),
        )
    except (SandboxApiError, OSError, Exception) as exc:  # noqa: BLE001 â€” fail closed
        updates["status"] = "failed_closed"
        updates["terminal_reason"] = "sandbox_reproduce_failed"
        updates["errors"] = list(state.get("errors") or []) + [
            {
                "code": "sandbox_reproduce_failed",
                "message": str(exc),
                "retryable": False,
                "node": "reproduce",
            }
        ]
        updates["audit_events"] = append_audit(
            {**state, **updates}, "reproduce", "error", str(exc)
        )
    return updates


@escalation_report_boundary
def node_secret_coverage_gate(state: RunState) -> dict[str, Any]:
    """Stop before patching if the rendered workload has uncovered Secret refs."""
    if state.get("status") in {"failed_closed", "escalated", "blocked"}:
        return {}
    gaps = required_secret_gaps(state)
    if not gaps:
        return {}
    reason = "unresolved_secret_dependency"
    summary = "Rendered workload requires Secret data that is not available in the sandbox fixtures"
    detail = f"{len(gaps)} required Secret reference(s) are uncovered"

    updates: dict[str, Any] = {"status": "escalated", "terminal_reason": reason}
    updates["escalation_report"] = _escalation(
        {**state, **updates},
        reason_code=reason,
        summary=summary,
        what_happened=detail,
        why_no_fix="Patch generation is stopped until Secret dependencies are safely available and verified",
        attempts=[{"kind": "other", "status": "blocked", "detail": detail}],
        next_checks=[
            "Provide approved synthetic fixtures for " + "; ".join(
                f"{item['namespace']}/{item['secret_name']}"
                + (f"[{item['key']}]" if item.get("key") else "")
                + f" ({item['workload_kind']}/{item['workload_name']})"
                for item in gaps[:8]
            )[:4_000],
            "Review the complete Secret coverage report and rerun reproduction",
        ],
    )
    updates["audit_events"] = append_audit(state, "secret_coverage", "escalated", detail)
    return updates


def _localization_observation(state: RunState) -> dict[str, Any]:
    # Keep caller/APM fields, then fill missing provider-neutral fields from the
    # sandbox signature. This matters when a caller supplied a partial runtime
    # observation: signature and trace comparisons should still be complete.
    observation = dict(state.get("runtime_observation") or {})
    signature = state.get("failure_signature") or {}
    normalized = signature.get("normalized") if isinstance(signature.get("normalized"), dict) else {}
    if signature.get("stack_trace"):
        observation.setdefault("stack_trace", signature["stack_trace"])
    if signature.get("span_sequence"):
        observation.setdefault("span_sequence", signature["span_sequence"])
    if signature.get("stack_fingerprint"):
        observation.setdefault("stack_fingerprint", signature["stack_fingerprint"])
    if normalized:
        for key, value in normalized.items():
            observation.setdefault(key, value)
    if signature.get("key"):
        observation.setdefault("normalized_stack_trace", signature["key"])
    return observation


@escalation_report_boundary
def node_localize(state: RunState) -> dict[str, Any]:
    """Resolve healthy baselines and rank runtime/source candidates before patching.

    The node is deliberately fail-open for legacy runs: if Supabase scope or
    credentials are absent, it records a skipped localization result and leaves
    the existing diagnosis/template path intact.
    """
    if state.get("status") in {"failed_closed", "escalated", "blocked"}:
        return {"updated_at": utc_now()}
    halt = _budget_halt_updates(state, "localize")
    if halt:
        return halt
    updates = _touch(state, "localize")
    updates["healthy_trace_comparisons"] = []
    updates["fault_candidates"] = []

    if os.environ.get("RAPHAEL_HEALTHY_CATALOG_ENABLED", "0").lower() not in {"1", "true", "yes", "on"}:
        updates["localization_result"] = {"status": "skipped", "reason": "catalog_disabled"}
        return updates
    # One backend deployment is bound to one catalog scope. Request fields do
    # not establish authorization; the interface bearer is not a tenant JWT.
    client_id = os.environ.get("RAPHAEL_CLIENT_ID", "").strip()
    company_id = os.environ.get("RAPHAEL_COMPANY_ID", "").strip()
    observation = _localization_observation(state)
    if not company_id or not client_id or any(
        record.get(field) is not None and record.get(field) != expected
        for record in (state, observation)
        for field, expected in (("company_id", company_id), ("client_id", client_id))
    ):
        updates["localization_result"] = {"status": "skipped", "reason": "catalog_scope_rejected"}
        return updates

    # Historical similarity is useful even when the customer healthy catalog
    # is temporarily unavailable; keep its result separate from the canonical
    # healthy-trace comparison contract.
    gateway = ModelGateway()
    model_results = dict(state.get("model_results") or {})
    similarity = gateway.similar_incidents(state)
    if similarity is not None:
        model_results["incident_similarity"] = similarity
    elif model_error(gateway):
        model_results["incident_similarity"] = {
            "available": False,
            "reason": model_error(gateway),
        }
    updates["model_results"] = model_results
    updates["audit_events"] = _model_audit({**state, **updates}, "localize", "incident_similarity", similarity, gateway)

    try:
        store = SupabaseHealthyCatalogStore()
    except SupabaseCatalogError as exc:
        updates["localization_result"] = {
            "status": "skipped",
            "reason": "supabase_catalog_unavailable",
            "message": str(exc),
        }
        updates["audit_events"] = append_audit(
            {**state, **updates}, "localize", "skipped", "supabase_catalog_unavailable"
        )
        return updates

    client_name = state.get("client_name")

    try:
        client = store.get_client(client_id)
        if (not isinstance(client, dict) or client.get("client_id") != client_id
                or client.get("status") != "active"):
            raise SupabaseCatalogError("catalog_client_unavailable")
        resolved_company_id = str(client["company_id"])
        if company_id and company_id != resolved_company_id:
            raise SupabaseCatalogError("company_id does not match the client registry")
        company_id = resolved_company_id
        client_name = client.get("client_name") or client_name

        observation = _localization_observation(state)
        correlation = state.get("correlation") or {}
        service_name = str(
            observation.get("service_name")
            or correlation.get("workload")
            or (state.get("repository") or {}).get("name")
            or "unknown"
        )
        environment = str(
            observation.get("environment")
            or state.get("target_environment")
            or os.environ.get("RAPHAEL_DEFAULT_ENVIRONMENT")
            or "unknown"
        )
        operation = str(
            observation.get("operation")
            or correlation.get("operation")
            or correlation.get("check_name")
            or ("deploy" if (state.get("failure_signature") or {}).get("class") == "bad_image_reference" else None)
            or "unknown"
        )
        baselines = store.list_healthy_traces(
            company_id=company_id,
            client_id=client_id,
            service_name=service_name,
            environment=environment,
            operation=operation,
        ) if operation != "unknown" else []
        repository_info = state.get("repository") or {}
        repository_name = "/".join(
            part for part in (repository_info.get("owner"), repository_info.get("name")) if part
        )
        expected_scope = {"company_id": company_id, "client_id": client_id,
                          "service_name": service_name, "environment": environment,
                          "operation": operation, "repository": repository_name}
        baselines = [row for row in baselines if isinstance(row, dict)
                     and row.get("verified_healthy") is True
                     and all(row.get(field) == value for field, value in expected_scope.items())]

        unhealthy = dict(observation)
        unhealthy.setdefault("operation", operation)
        if state.get("failure_signature", {}).get("key"):
            unhealthy.setdefault(
                "normalized_stack_trace", state["failure_signature"]["key"]
            )
        # Promote the deepest application frame into the comparison payload so
        # healthy baselines can confirm whether the failing source anchor is
        # the same one (even when the telemetry adapter only supplied a raw
        # stack string).
        stack_trace = observation.get("stack_trace") or observation.get("exception.stacktrace")
        stack_anchors = (
            extract_stack_trace_anchors(stack_trace, "ev-localize-stack")
            if isinstance(stack_trace, str)
            else []
        )
        if stack_anchors:
            top_stack = stack_anchors[0]
            unhealthy.setdefault("source_file", top_stack.file_path)
            unhealthy.setdefault("source_line", top_stack.line_number)
            unhealthy.setdefault("source_symbol", top_stack.symbol_name)
        comparisons = []
        for baseline in baselines:
            scoped_unhealthy = {
                **unhealthy,
                "company_id": company_id,
                "client_id": client_id,
                "service_name": service_name,
                "environment": environment,
                "operation": operation,
            }
            # Compare against the already scoped baseline rows. Calling the
            # adapter query helper inside this loop would re-fetch every
            # baseline once per baseline and duplicate comparison records.
            comparisons.append(compare_trace_to_healthy(scoped_unhealthy, baseline).to_dict())
        updates["company_id"] = company_id
        updates["client_id"] = client_id
        if client_name:
            updates["client_name"] = str(client_name)
        updates["healthy_trace_comparisons"] = comparisons
        trace_prediction = gateway.trace_anomaly({**state, **updates}, baseline=baselines[0] if baselines else None)
        if trace_prediction is not None:
            updates["model_results"]["trace_anomaly"] = trace_prediction
        else:
            updates["model_results"]["trace_anomaly"] = {"available": False, "reason": model_error(gateway)}
        updates["audit_events"] = _model_audit({**state, **updates}, "localize", "trace_anomaly", trace_prediction, gateway)

        anchors = list(stack_anchors)
        spans = observation.get("span_sequence") or observation.get("spans") or []
        trace_anchor = None
        if isinstance(spans, list) and spans and baselines:
            golden = baselines[0].get("span_sequence") or []
            trace_anchor = extract_trace_divergence_anchor(
                spans, [span_name(item) for item in golden], "ev-localize-trace"
            )
            if trace_anchor:
                anchors.append(trace_anchor)
        route = observation.get("route") or observation.get("http_route")
        if isinstance(route, str) and baselines:
            route_map = baselines[0].get("route_handler_map") or baselines[0].get("route_handler_maps") or {}
            if isinstance(route_map, dict):
                route_anchor = extract_route_to_handler_anchor(route, route_map, "ev-localize-route")
                if route_anchor:
                    anchors.append(route_anchor)
        normalized = (state.get("failure_signature") or {}).get("normalized") or {}
        if isinstance(normalized, dict) and normalized.get("reason"):
            anchors.extend(
                extract_kubernetes_manifest_anchors(
                    {
                        "reason": normalized.get("reason"),
                        "manifest_path": (state.get("manifests") or {}).get("path"),
                    },
                    "ev-localize-k8s",
                )
            )

        repository = state.get("repository") or {}
        changed_hunks = list(state.get("changed_diff_hunks") or observation.get("changed_diff_hunks") or [])
        # Enrich anchors with optional real coverage/import/log evidence. These
        # signals are advisory and never replace stack/diff/trace evidence.
        coverage = load_coverage(state.get("workspace_path"))
        dependency_graph = build_dependency_graph(state.get("workspace_path"))
        anchors = [resolve_anchor(anchor, state.get("workspace_path")) for anchor in anchors]
        anchor_path = stack_anchors[0].file_path if stack_anchors else ""
        log_blob = " ".join(
            str(item.get("summary") or item.get("content_excerpt") or "")
            for item in state.get("evidence") or [] if isinstance(item, dict)
        ).lower()
        for anchor in anchors:
            anchor.raw_details["coverage_relevance"] = coverage_relevance(coverage, anchor.file_path, anchor.line_number)
            anchor.raw_details["dependency_relevance"] = dependency_relevance(
                dependency_graph, anchor.file_path, anchor_path
            ) if anchor_path else 0.0
            anchor.raw_details["log_match"] = bool(
                anchor.signal_type == "log" or (anchor.symbol_name and anchor.symbol_name.lower() in log_blob)
            )
        failure_class = str(
            ((state.get("diagnosis") or {}).get("classification") or {}).get("failure_class")
            or (state.get("failure_signature") or {}).get("class")
            or state.get("failure_class_hint")
            or "generic_failure"
        )
        candidates = []
        if anchors or changed_hunks:
            candidates = CandidateScorer().generate_and_rank_candidates(
                repository=f"{repository.get('owner', 'unknown')}/{repository.get('name', 'unknown')}",
                git_sha=str(state.get("commit_sha") or "unknown"),
                anchors=anchors,
                changed_diff_hunks=changed_hunks,
                failure_class=failure_class,
                first_divergent_anchor=trace_anchor,
                workspace_path=state.get("workspace_path"),
            )
        canonical_candidates = [candidate.to_dict() for candidate in candidates]
        ranked = gateway.rank_candidates(
            {**state, **updates}, canonical_candidates, comparisons
        )
        if ranked is not None:
            canonical_candidates = ranked["candidates"]
            model_results = dict(updates.get("model_results") or {})
            model_results["candidate_ranker"] = ranked.get("model") or {}
            updates["model_results"] = model_results
        elif model_error(gateway):
            model_results = dict(updates.get("model_results") or {})
            model_results["candidate_ranker"] = {
                "available": False,
                "reason": model_error(gateway),
            }
            updates["model_results"] = model_results
        updates["audit_events"] = _model_audit({**state, **updates}, "localize", "candidate_ranker", ranked.get("model") if ranked else None, gateway)
        updates["fault_candidates"] = canonical_candidates
        updates["localization_result"] = {
            "status": "completed",
            "company_id": company_id,
            "client_id": client_id,
            "service_name": service_name,
            "environment": environment,
            "operation": operation,
            "baseline_count": len(baselines),
            "comparison_count": len(comparisons),
            "candidate_count": len(candidates),
        }
        repository_info = state.get("repository") or {}
        repository_name = "/".join(
            part for part in (repository_info.get("owner"), repository_info.get("name")) if part
        )
        approved_image = resolve_approved_image_replacement(
            state.get("failure_signature") or {},
            baselines,
            company_id=company_id,
            client_id=client_id,
            repository=repository_name,
            service_name=service_name,
            environment=environment,
            sandbox_backend=state.get("sandbox_backend"),
        )
        target_environment = state.get("target_environment")
        if (
            approved_image
            and target_environment
            and environment != str(target_environment)
        ):
            approved_image = None
        if approved_image:
            updates["localization_result"]["approved_image_replacement"] = approved_image
        updates["audit_events"] = append_audit(
            {**state, **updates},
            "localize",
            "completed",
            f"baselines={len(baselines)} comparisons={len(comparisons)} candidates={len(candidates)}",
        )
    except Exception as exc:  # noqa: BLE001 â€” localization must not bypass existing safety gates
        updates["localization_result"] = {
            "status": "error",
            "reason": "localization_failed",
            "message": str(exc) if isinstance(exc, SupabaseCatalogError) else type(exc).__name__,
        }
        updates["healthy_trace_comparisons"] = []
        updates["fault_candidates"] = []
        updates["audit_events"] = append_audit(
            {**state, **updates}, "localize", "error", "localization_failed"
        )
    return updates


@escalation_report_boundary
def node_patch(state: RunState) -> dict[str, Any]:
    if state.get("status") in {"failed_closed", "escalated", "blocked"} or (
        ((state.get("diagnosis") or {}).get("classification") or {}).get("category")
        == "blocked"
    ):
        return {"updated_at": utc_now()}
    coverage_halt = node_secret_coverage_gate(state)
    if coverage_halt:
        return coverage_halt
    halt = _budget_halt_updates(state, "patch")
    if halt:
        return halt
    updates = _touch(state, "patch")
    updates = _ensure_fix_rules(state, updates)
    merged_for_patch = {**state, **updates}
    repro = state.get("reproduction_result") or {}
    if not repro.get("reproduced"):
        updates["status"] = "escalated"
        updates["terminal_reason"] = "reproduction_failed"
        updates["escalation_report"] = _escalation(
            {**state, **updates},
            reason_code="reproduction_failed",
            summary="Failure signature was not reproduced in sandbox",
            what_happened="Reproduce node did not observe a reproduced failure signature",
            why_no_fix="Cannot propose a validated fix without reproduction",
            attempts=[
                {
                    "kind": "reproduce",
                    "status": "failed",
                    "detail": repro.get("message") or "not reproduced",
                }
            ],
            next_checks=[
                "Inspect sandbox fidelity gaps",
                "Confirm workload manifests in the fixture workspace",
            ],
        )
        updates["audit_events"] = append_audit(
            {**state, **updates}, "patch", "escalated", "reproduction_failed"
        )
        return updates

    attempt_count = int((state.get("attempt_count") or {}).get("patch", 0))
    if attempt_count >= max_patch_attempts():
        updates["status"] = "escalated"
        updates["terminal_reason"] = "budget_exhausted"
        updates["escalation_report"] = _escalation(
            {**state, **updates},
            reason_code="budget_exhausted",
            summary="Patch attempt budget exhausted",
            what_happened=f"Already used {attempt_count} patch attempts",
            why_no_fix="Attempt budget exhausted without a validated fix",
            attempts=[
                {
                    "kind": "patch",
                    "status": "failed",
                    "detail": "budget_exhausted",
                    **({"patch_id": state["active_patch_id"]} if state.get("active_patch_id") is not None else {}),
                }
            ],
        )
        updates.pop("validation_retryable", None)
        updates["audit_events"] = append_audit(
            {**state, **updates}, "patch", "escalated", "budget_exhausted"
        )
        return updates

    gateway = ModelGateway()
    model_selection = gateway.select_patch(merged_for_patch)
    model_results = dict(state.get("model_results") or {})
    if model_selection is not None:
        model_results["patch_selector"] = model_selection
        updates["model_results"] = model_results
        safe_template = model_selection.get("safe_template")
        if model_selection.get("policy_allowed") and safe_template:
            # Private handoff key is consumed by patch/templates.py and is not
            # persisted into the public run_record contract.
            merged_for_patch = {
                **state,
                **updates,
                "_model_safe_template": safe_template,
            }
    elif model_error(gateway):
        model_results["patch_selector"] = {
            "available": False,
            "reason": model_error(gateway),
        }
        updates["model_results"] = model_results

    updates["audit_events"] = _model_audit({**state, **updates}, "patch", "patch_selector", model_selection, gateway)
    try:
        proposal = propose_patch(merged_for_patch)
    except TemplateRefusal as refusal:
        # A missing/ambiguous target or unevidenced value is not a patch attempt.
        # Do not persist a marker proposal or send a no-op deploy to the connector.
        reason = refusal.reason
        updates["status"] = "escalated"
        updates["terminal_reason"] = reason
        updates["escalation_report"] = _escalation(
            {**state, **updates},
            reason_code=reason,
            summary="No evidence-backed deterministic patch available",
            what_happened=str(refusal),
            why_no_fix="No safe file change can be justified by the observed signature",
            attempts=[{"kind": "patch", "status": "blocked", "detail": reason}],
        )
        updates["audit_events"] = append_audit(
            {**state, **updates}, "patch", "refused", reason
        )
        return updates
    if proposal.get("policy_status") == "rejected":
        # Count the rejected attempt toward budget, then escalate if exhausted next loop
        patches = list(state.get("candidate_patches") or [])
        patches.append(without_patch_content(proposal))
        attempts = dict(state.get("attempt_count") or {"diagnosis": 0, "patch": 0})
        attempts["patch"] = int(proposal["attempt"])
        updates["candidate_patches"] = patches
        updates["active_patch_id"] = proposal["patch_id"]
        updates["attempt_count"] = attempts
        reason = "model_required" if any(
            v.get("rule") == "model_required"
            for v in (proposal.get("policy_violations") or [])
            if isinstance(v, dict)
        ) else "policy_blocked"
        updates["policy_decisions"] = list(state.get("policy_decisions") or []) + [
            {
                "rule": "patch_policy",
                "decision": "deny",
                "message": "; ".join(
                    v.get("message", v.get("rule", ""))
                    for v in (proposal.get("policy_violations") or [])
                ),
                "at": utc_now(),
            }
        ]
        updates["status"] = "escalated"
        updates["terminal_reason"] = reason
        updates["escalation_report"] = _escalation(
            {**state, **updates},
            reason_code=reason,
            summary="Patch rejected by policy"
            if reason == "policy_blocked"
            else "Issue fix requires model or known failure class",
            what_happened="Constrained patch failed allowlist/secret/privilege checks"
            if reason == "policy_blocked"
            else "No LLM patch and no template for issue route",
            why_no_fix="Policy rejected the candidate patch"
            if reason == "policy_blocked"
            else "Enable RAPHAEL_LLM_DIAGNOSIS + RAPHAEL_LLM_PATCH or set raphael-failure-class",
            attempts=[
                {
                    "kind": "patch",
                    "status": "blocked",
                    "detail": reason,
                    "patch_id": proposal["patch_id"],
                }
            ],
        )
        updates["audit_events"] = append_audit(
            {**state, **updates}, "patch", "policy_rejected", proposal["patch_id"]
        )
        return updates

    patches = list(state.get("candidate_patches") or [])
    patches.append(proposal)
    attempts = dict(state.get("attempt_count") or {"diagnosis": 0, "patch": 0})
    attempts["patch"] = int(proposal["attempt"])
    updates["candidate_patches"] = patches
    updates["active_patch_id"] = proposal["patch_id"]
    updates["attempt_count"] = attempts
    updates["validation_retryable"] = False
    updates["policy_decisions"] = list(state.get("policy_decisions") or []) + [
        {
            "rule": "patch_allowlist_and_secrets",
            "decision": "allow",
            "message": "Phase 2/6 patch policy allow",
            "at": utc_now(),
        }
    ]
    updates["audit_events"] = append_audit(
        {**state, **updates}, "patch", "proposed", proposal["patch_id"]
    )
    return updates

def _deploy_body_for_patch(
    state: RunState, patch: dict[str, Any] | None
) -> dict[str, Any]:
    manifests = state.get("manifests") or {}
    hint = (patch or {}).get("sandbox_deploy_hint") or {}
    path = hint.get("manifests_path") or manifests.get("path") or "deploy/manifests"
    body: dict[str, Any] = {
        "repository_sha": state["commit_sha"],
        "workspace_path": state.get("workspace_path") or str(DEFAULT_SCENARIO),
        "manifests": {
            "type": manifests.get("type", "yaml"),
            "path": path,
        },
        "wait_seconds": 5,
    }
    if hint.get("use_files_as_patch") and patch:
        files = [
            {"path": f["path"], "content": f["content"]}
            for f in (patch.get("files") or [])
            if f.get("action") != "delete" and isinstance(f.get("content"), str)
        ]
        if files:
            # Deploy from original manifests path with overlay patch files.
            body["manifests"]["path"] = manifests.get("path") or "deploy/manifests"
            body["patch"] = {"files": files}
    return body


@escalation_report_boundary
def node_validate(state: RunState) -> dict[str, Any]:
    if state.get("status") in {"failed_closed", "escalated"}:
        return {"updated_at": utc_now(), "validation_retryable": False}
    halt = _budget_halt_updates(state, "validate")
    if halt:
        halt["validation_retryable"] = False
        return halt
    updates = _touch(state, "validate")

    mode = state.get("sandbox_mode") or "skipped"
    refused = simulation_refusal(mode=mode, backend=state.get("sandbox_backend"))
    if refused:
        return _simulation_refusal_updates(state, "validate", refused)
    sandbox_id = state.get("sandbox_id")
    before_key = (state.get("failure_signature") or {}).get("key")
    # Prefer the pre-fix signature key from reproduction.
    repro_key = (state.get("reproduction_result") or {}).get("signature_key")
    if repro_key:
        before_key = repro_key
    active = state.get("active_patch_id")
    patch = next(
        (p for p in (state.get("candidate_patches") or []) if p.get("patch_id") == active),
        None,
    )

    # Make the localization-to-sandbox handoff explicit and inspectable. The
    # sandbox remains contract-compatible (it accepts only patch files), while
    # this audit event tells operators whether the selected patch actually
    # touches one of the ranked runtime candidates.
    localized_candidates = list(state.get("fault_candidates") or [])
    if localized_candidates:
        patch_paths = {
            str(item.get("path") or "").replace("\\", "/").lstrip("./")
            for item in (patch or {}).get("files") or []
        }
        candidate_paths = {
            str(item.get("path") or "").replace("\\", "/").lstrip("./")
            for item in localized_candidates
            if item.get("path")
        }
        matched_paths = sorted(patch_paths & candidate_paths)
        top = localized_candidates[0]
        event = "localized_candidate_patch_match" if matched_paths else "localized_candidate_patch_mismatch"
        detail = (
            f"top={top.get('path')}:{top.get('line')} patch_paths={len(patch_paths)} "
            f"matched={','.join(matched_paths) if matched_paths else 'none'}"
        )
        updates["audit_events"] = append_audit(
            {**state, **updates}, "validate", event, detail
        )

    if mode == "recorded_stub":
        recorded = _load_recorded()
        validation = recorded["validation"]
        finalized = recorded["finalize"]
        updates["validation_results"] = list(state.get("validation_results") or []) + [
            validation
        ]
        updates["result_id"] = finalized["result_id"]
        updates["validated_fix_record"] = finalized["record"]
        updates["failure_signature"] = recorded["observe_fixed"]["signature"]
        updates["validation_retryable"] = False
        updates["audit_events"] = append_audit(
            {**state, **updates}, "validate", "recorded_stub", finalized["result_id"]
        )
        return updates

    if mode == "skipped" and _is_issue_route(state):
        # Local/CI issue path without live sandbox: mint a local result_id for snippet delivery.
        if not patch or patch.get("policy_status") != "allowed":
            updates["status"] = "escalated"
            updates["terminal_reason"] = "validation_failed"
            updates["validation_retryable"] = False
            updates["escalation_report"] = _escalation(
                {**state, **updates},
                reason_code="validation_failed",
                summary="No allowed patch to propose on issue route",
                what_happened="Skipped-sandbox issue validate requires an allowed patch",
                why_no_fix="Cannot deliver a fix snippet without an allowed patch",
            )
            return updates
        result_id = f"issue-local-{state['run_id']}"
        updates["result_id"] = result_id
        updates["validation_retryable"] = False
        updates["audit_events"] = append_audit(
            {**state, **updates}, "validate", "issue_skipped_sandbox", result_id
        )
        return updates

    client = SandboxClient()
    try:
        assert sandbox_id, "sandbox_id required for live validate"
        resource = rollout_resource(state.get("failure_signature") or {})
        client.deploy_revision(sandbox_id, _deploy_body_for_patch(state, patch))
        after = client.observe_failure(sandbox_id, {})
        updates["failure_signature"] = after["signature"]
        validation = client.run_validation(
            sandbox_id,
            {
                "plan": {
                    "commands": [],
                    "health_checks": [
                        {
                            "type": "rollout",
                            "resource": resource,
                            "mandatory": True,
                        },
                        {"type": "signature_absent", "mandatory": True},
                    ],
                    "compare_to_signature_key": before_key,
                }
            },
        )
        validation_results = list(state.get("validation_results") or []) + [validation]
        # Evaluate optional silent-failure correctness signals against the
        # post-patch observation before repeatability checks.
        runtime_observation = dict(state.get("runtime_observation") or {})
        signal_specs = list(runtime_observation.get("validation_signals") or state.get("validation_signals") or [])
        if signal_specs:
            current_observation = {
                **runtime_observation,
                "failure_signature": after.get("signature") if isinstance(after, dict) else None,
            }
            signal_checks = evaluate_validation_signals(
                signal_specs,
                baseline=runtime_observation.get("healthy_baseline") or {},
                current=current_observation,
            )
            validation.setdefault("checks", []).extend(signal_checks)
            mandatory_failed = any(
                check.get("mandatory", True) and check.get("status") != "passed"
                for check in signal_checks
            )
            if mandatory_failed:
                validation["passed"] = False
            validation["full_validation"] = bool(validation.get("passed")) and bool(validation.get("full_validation"))
            updates["audit_events"] = append_audit(
                {**state, **updates}, "validate", "correctness_signals", f"checks={len(signal_checks)} mandatory_failed={mandatory_failed}"
            )
        # A successful single run is not enough for causal confidence. Repeat
        # the exact patch/deploy/observe/health sequence up to three times.
        try:
            repeat_count = max(1, min(3, int(os.environ.get("RAPHAEL_VALIDATION_REPEATS", "3"))))
        except ValueError:
            repeat_count = 3
        repeat_failures = 0
        if validation.get("passed") and not validation.get("fail_closed"):
            for repeat_index in range(2, repeat_count + 1):
                client.deploy_revision(sandbox_id, _deploy_body_for_patch(state, patch))
                repeated_after = client.observe_failure(sandbox_id, {})
                repeated_validation = client.run_validation(
                    sandbox_id,
                    {
                        "plan": {
                            "commands": [],
                            "health_checks": [
                                {"type": "rollout", "resource": resource, "mandatory": True},
                                {"type": "signature_absent", "mandatory": True},
                            ],
                            "compare_to_signature_key": before_key,
                        }
                    },
                )
                validation_results.append({
                    **repeated_validation,
                    "repeat_index": repeat_index,
                    "observed_signature_key": (repeated_after.get("signature") or {}).get("key"),
                })
                if not repeated_validation.get("passed") or repeated_validation.get("fail_closed"):
                    repeat_failures += 1
                    validation = repeated_validation
                    break
            if repeat_failures == 0 and repeat_count > 1:
                updates["audit_events"] = append_audit(
                    {**state, **updates}, "validate", "repeatability_passed", f"runs={repeat_count}"
                )
        updates["validation_results"] = validation_results
        if not validation.get("passed") or validation.get("fail_closed"):
            patch_attempts = int((state.get("attempt_count") or {}).get("patch", 0))
            if patch_attempts < max_patch_attempts() and not validation.get("fail_closed"):
                updates["validation_retryable"] = True
                updates["audit_events"] = append_audit(
                    {**state, **updates},
                    "validate",
                    "retry_patch",
                    f"attempt={patch_attempts}",
                )
                return updates
            if validation.get("fail_closed"):
                updates["status"] = "failed_closed"
                updates["terminal_reason"] = "validation_failed_or_unavailable"
            else:
                updates["status"] = "escalated"
                updates["terminal_reason"] = "validation_failed"
                updates["escalation_report"] = _escalation(
                    {**state, **updates},
                    reason_code="validation_failed",
                    summary="Validation failed and patch budget exhausted",
                    what_happened="Sandbox validation did not pass after patch attempts",
                    why_no_fix="No passing patch within attempt budget",
                    attempts=[
                        {
                            "kind": "validate",
                            "status": "failed",
                            "detail": "validation_failed",
                            "patch_id": active,
                        }
                    ],
                )
            updates["validation_retryable"] = False
            updates["audit_events"] = append_audit(
                {**state, **updates},
                "validate",
                "fail_closed" if updates["status"] == "failed_closed" else "escalated",
                "validation did not pass",
            )
            if sandbox_id and updates["status"] in {"failed_closed", "escalated"}:
                try:
                    client.destroy_sandbox(sandbox_id, {"reason": "agent-validate-failed"})
                except Exception:  # noqa: BLE001
                    pass
            return updates

        finalized = client.finalize_result(
            sandbox_id, {"notes": "phase2 validated fix"}
        )
        updates["result_id"] = finalized["result_id"]
        updates["validated_fix_record"] = finalized.get("record")
        updates["validation_retryable"] = False
        updates["audit_events"] = append_audit(
            {**state, **updates}, "validate", "finalized", finalized["result_id"]
        )
        try:
            client.destroy_sandbox(sandbox_id, {"reason": "agent-phase2-complete"})
        except Exception:  # noqa: BLE001
            pass
    except (SandboxApiError, OSError, AssertionError, Exception) as exc:  # noqa: BLE001
        updates["status"] = "failed_closed"
        updates["terminal_reason"] = "sandbox_validate_failed"
        updates["validation_retryable"] = False
        updates["errors"] = list(state.get("errors") or []) + [
            {
                "code": "sandbox_validate_failed",
                "message": str(exc),
                "retryable": False,
                "node": "validate",
            }
        ]
        updates["audit_events"] = append_audit(
            {**state, **updates}, "validate", "error", str(exc)
        )
        if sandbox_id:
            try:
                SandboxClient().destroy_sandbox(
                    sandbox_id, {"reason": "agent-validate-error"}
                )
            except Exception:  # noqa: BLE001
                pass
    return updates


def route_after_validate(state: RunState) -> RouteAfterValidate:
    if state.get("status") in {"failed_closed", "escalated"}:
        return "publish_or_escalate"
    if state.get("validation_retryable"):
        return "patch"
    if state.get("result_id"):
        return "publish_or_escalate"
    return "publish_or_escalate"


def _maybe_terminal_comment(state: RunState, updates: dict[str, Any]) -> None:
    """GH-M2â€“M4 terminal GitHub surfaces; never fail the graph or call sandbox HTTP."""
    merged = {**state, **updates}
    try:
        from raphael_agent.github_commands.auto_comments import maybe_on_terminal

        maybe_on_terminal(merged)
    except Exception:  # noqa: BLE001
        pass
    try:
        from raphael_agent.github_commands.check_runs import maybe_complete_check_run

        maybe_complete_check_run(merged)
    except Exception:  # noqa: BLE001
        return


def _persist_graph_outcome(state: RunState) -> None:
    """Report storage failures without logging payloads or exception messages."""
    try:
        open_run_store().save_run(for_run_record_validation(state))
    except Exception:  # Storage failure policy is separate from report validation.
        logging.getLogger(__name__).error("Run outcome persistence failed")


def node_publish_or_escalate(state: RunState) -> dict[str, Any]:
    failure = escalation_failure_updates(state)
    if failure:
        _persist_graph_outcome({**state, **failure})
        return failure
    if state.get("status") in {"failed_closed", "escalated"}:
        updates = {"current_node": None, "updated_at": utc_now()}
        if state.get("sandbox_mode") == "live" and state.get("sandbox_id"):
            try:
                SandboxClient().destroy_sandbox(state["sandbox_id"], {"reason": "agent-terminal-refusal"})
            except Exception:  # Cleanup remains retryable using the saved sandbox identity.
                updates["errors"] = list(state.get("errors") or []) + [{
                    "code": "sandbox_cleanup_failed", "message": "Terminal sandbox cleanup must be retried",
                    "retryable": True, "node": "publish_or_escalate",
                }]
        _persist_graph_outcome({**state, **updates})
        _maybe_terminal_comment(state, updates)
        record_run_outcome({**state, **updates})
        return updates

    halt = _budget_halt_updates(state, "publish_or_escalate")
    if halt:
        # Never publish after budget exhaust
        halt.update(escalation_failure_updates({**state, **halt}))
        halt["current_node"] = None
        halt["pull_request_url"] = None
        _persist_graph_outcome({**state, **halt})

        _maybe_terminal_comment(state, halt)
        record_run_outcome({**state, **halt})
        return halt

    updates = _touch(state, "publish_or_escalate")

    published = publish(state)
    updates["publish"] = published
    if not published.get("ok"):
        updates["status"] = "failed_closed"
        updates["terminal_reason"] = published.get("error") or "publish_failed"
        updates["pull_request_url"] = None
        updates["errors"] = list(state.get("errors") or []) + [
            {
                "code": published.get("error") or "publish_failed",
                "message": published.get("message") or "publish failed",
                "retryable": False,
                "node": "publish_or_escalate",
            }
        ]
        updates["audit_events"] = append_audit(
            {**state, **updates},
            "publish_or_escalate",
            "fail_closed",
            published.get("message"),
        )
    elif published.get("delivery") == "issue_snippet":
        updates["status"] = "success_fix_proposed"
        updates["terminal_reason"] = (
            "fix_snippet_dry_run" if published.get("dry_run") else "fix_snippet_posted"
        )
        updates["issue_comment_url"] = published.get("issue_comment_url")
        updates["pull_request_url"] = None
        updates["pull_request_branch"] = None
        updates["audit_events"] = append_audit(
            {**state, **updates},
            "publish_or_escalate",
            "success_fix_proposed",
            published.get("message"),
        )
    else:
        updates["status"] = "success_draft_pr_ready"
        updates["terminal_reason"] = (
            "draft_pr_dry_run" if published.get("dry_run") else "draft_pr_opened"
        )
        updates["pull_request_url"] = published.get("pull_request_url")
        updates["pull_request_branch"] = published.get("branch")
        updates["audit_events"] = append_audit(
            {**state, **updates},
            "publish_or_escalate",
            "success_draft_pr_ready",
            published.get("message"),
        )
    updates["current_node"] = None
    updates["updated_at"] = utc_now()

    # Persist inspectable run_record when a data dir is in use.
    merged = {**state, **updates}
    _persist_graph_outcome(merged)
    record_run_outcome(merged)
    _maybe_terminal_comment(state, updates)
    return updates


__all__ = [
    "node_ingest",
    "node_evidence",
    "node_diagnose",
    "node_reproduce",
    "node_localize",
    "node_patch",
    "node_validate",
    "node_publish_or_escalate",
    "route_after_validate",
]
