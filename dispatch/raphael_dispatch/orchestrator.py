from __future__ import annotations

import hashlib
import json
import copy
import threading
import uuid
from dataclasses import dataclass
from functools import wraps
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from raphael_agent.store import open_run_store
from raphael_agent.budgets import check_budgets, max_patch_attempts_budget, sandbox_http_timeout_seconds
from raphael_agent.evidence.redaction import redact_evidence_item, redact_text
from raphael_agent.evidence.boundary import bounded_evidence, redact_manifest, redact_value, MAX_ITEMS
from raphael_agent.graph.nodes import (
    node_diagnose,
    node_localize,
    node_patch,
    node_publish_or_escalate,
    node_secret_coverage_gate,
)
from raphael_agent.graph.state import initial_run_state
from raphael_agent.store import RunStore
from raphael_agent.sandbox_config import secret_fixture_args
from raphael_agent.simulation_guard import ERROR_CODE as SIMULATION_ERROR, simulation_refusal
from raphael_agent.validation import rollout_resource
from raphael_agent.store.patch_content import without_patch_content
from raphael_agent.escalation_validation import escalation_failure_updates

from .patch_store import EphemeralPatchStore
from . import fix_loop as fix_loop_mode
from .shared_state import SharedStateLock, shared_state_enabled
from .protocol import ALLOWED_VERBS, PROTOCOL_VERSION, ProtocolValidationError, get_schemas


Node = Callable[[dict[str, Any]], dict[str, Any]]


def state_transaction(method: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(method)
    def locked(self: Any, *args: Any, **kwargs: Any) -> Any:
        with self._state_lock:
            return method(self, *args, **kwargs)
    return locked


class OrchestrationError(ProtocolValidationError):
    """Raised when a connector message cannot advance its job state."""


class ResultInProgress(OrchestrationError):
    status_code = 409


class ActionCompleted(OrchestrationError):
    """A result committed before its old heartbeat received the response."""

    def __init__(self, claim: dict[str, Any]) -> None:
        super().__init__("action already completed")
        self.claim = claim


@dataclass
class AgentHooks:
    """Agent-owned state transitions used by dispatch; tests may inject fakes."""

    diagnose: Node = node_diagnose
    localize: Node = node_localize
    patch: Node = node_patch
    publish: Node = node_publish_or_escalate


@dataclass
class Orchestrator:
    """Deterministic connector job state machine.

    Dispatch owns sequencing, budgets, idempotency, and leases. Diagnosis, localization,
    and patch generation remain in ``agent/`` and are called through ``AgentHooks``.
    """

    store: RunStore | None = None
    hooks: AgentHooks | None = None
    clock: Callable[[], datetime] | None = None
    patch_store: EphemeralPatchStore | None = None
    final_patch_store: fix_loop_mode.FinalPatchStore | None = None

    def __post_init__(self) -> None:
        self.store = self.store or open_run_store()
        self.hooks = self.hooks or AgentHooks()
        self.clock = self.clock or (lambda: datetime.now(timezone.utc))
        self.patch_store = self.patch_store or EphemeralPatchStore()
        # Phase 3b: the connector loop's validated patch, kept out of run state.
        self.final_patch_store = self.final_patch_store or fix_loop_mode.open_final_patch_store()
        self.jobs: dict[str, dict[str, Any]] = {}
        self._state_lock = threading.RLock()
        if shared_state_enabled():
            # Vercel mode: serialize across instances through Postgres instead.
            self._state_lock = SharedStateLock(self)
        self._processing_actions: set[tuple[str, str]] = set()

    @staticmethod
    def _is_active_dispatch_state(state: dict[str, Any]) -> bool:
        dispatch = state.get("dispatch")
        return (
            isinstance(dispatch, dict)
            and dispatch.get("stage") != "terminal"
            and dispatch.get("pending_action") is not None
        )

    @staticmethod
    def _lease_is_expired(state: dict[str, Any], current: datetime) -> bool:
        """Apply the one lease-staleness rule used at startup and while running."""
        dispatch = state["dispatch"]
        ttl = int(dispatch.get("lease_ttl_seconds") or 0)
        claim = dispatch.get("claim")
        if claim:
            expiry = datetime.fromisoformat(str(claim["lease_expires_at"]).replace("Z", "+00:00"))
            return current >= expiry
        if ttl <= 0:
            return False
        last = datetime.fromisoformat(str(dispatch["last_activity_at"]).replace("Z", "+00:00"))
        return (current - last).total_seconds() > ttl

    def _expire_lease(self, state: dict[str, Any]) -> dict[str, Any]:
        """Fail closed using the shared terminal transition for an abandoned job."""
        state["errors"] = list(state.get("errors") or []) + [
            {"code": "job_lease_expired", "message": "connector lease expired", "retryable": False}
        ]
        state["status"] = "failed_closed"
        state["terminal_reason"] = "job_lease_expired"
        terminal = self._terminal(state, "failed")
        self._save(state)
        return terminal

    @state_transaction
    def rehydrate(self, *, now: datetime | None = None) -> list[dict[str, Any]]:
        """Restore valid pending jobs, terminalizing persisted jobs whose lease already expired."""
        current = (now or self.clock()).astimezone(timezone.utc)
        terminals: list[dict[str, Any]] = []
        terminals.extend(getattr(self._state_lock, "refresh_terminals", []))  # Vercel mode
        assert self.store is not None
        for state in self.store.iter_runs():
            if not self._is_active_dispatch_state(state):
                continue
            if self._lease_is_expired(state, current):
                terminals.append(self._expire_lease(state))
                continue
            if state["dispatch"].get("patch_payloads_omitted"):
                terminals.append(self._lost_patch_context(state))
                continue
            self.jobs.setdefault(state["run_id"], state)
        return terminals

    def _lost_patch_context(self, state: dict[str, Any]) -> dict[str, Any]:
        """Never replay metadata as though it were the original executable patch."""
        state["status"] = "failed_closed"
        state["terminal_reason"] = "patch_context_lost_on_restart"
        terminal = self._terminal(state, "failed")
        self._save(state)
        return terminal

    def _now(self) -> str:
        return self.clock().astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

    def _envelope(self, *, job_id: str | None, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        envelope = {
            "protocol_version": PROTOCOL_VERSION,
            "message_id": str(uuid.uuid4()),
            "kind": kind,
            "sent_at": self._now(),
            "payload": payload,
        }
        if job_id is not None:
            envelope["job_id"] = job_id
        get_schemas().validate_envelope(envelope)
        return envelope

    @staticmethod
    def _fingerprint(value: dict[str, Any]) -> str:
        raw = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    @staticmethod
    def _repository(job: dict[str, Any]) -> dict[str, Any]:
        source = dict(job.get("repository") or {})
        clone_url = str(source["clone_url"])
        parsed = urlparse(clone_url)
        pieces = [piece for piece in parsed.path.strip("/").split("/") if piece]
        name = str(source.get("name") or (pieces[-1] if pieces else "repository")).removesuffix(".git")
        owner = str(source.get("owner") or (pieces[-2] if len(pieces) > 1 else "customer"))
        return {"owner": owner, "name": name, "clone_url": clone_url}

    _EXTERNAL_TERMINAL_STATUSES = frozenset({"cancelled", "escalated"})

    @staticmethod
    def _preserve_external_terminal(state: dict[str, Any], stored: dict[str, Any]) -> None:
        state["status"] = stored["status"]
        if stored.get("terminal_reason") is not None:
            state["terminal_reason"] = stored["terminal_reason"]
        for field in ("audit_events", "feedback_history", "updated_at"):
            if field in stored:
                state[field] = stored[field]

    def _sync_external_terminal(self, state: dict[str, Any], *, allow_destroy: bool = True) -> list[dict[str, Any]] | None:
        """Reconcile an in-memory job with external cancel/escalate written via apply_run_action()."""
        if self.store is None:
            return None
        stored = self.store.get_run(state["run_id"])
        if stored is None or stored.get("status") not in self._EXTERNAL_TERMINAL_STATUSES:
            return None
        self._preserve_external_terminal(state, stored)
        final_status = "cancelled" if stored["status"] == "cancelled" else "escalated"
        dispatch = state.setdefault("dispatch", {})
        if dispatch.get("stage") == "terminal":
            terminal = dispatch.get("terminal_message")
            return [terminal] if terminal else []
        if allow_destroy and state.get("sandbox_id") and dispatch.get("stage") != "destroy_sandbox":
            action = self._issue_action(state, "destroy_sandbox", {"reason": final_status})
            return [action]
        if dispatch.get("stage") == "destroy_sandbox":
            return None
        return [self._terminal(state, final_status)]

    def _save(self, state: dict[str, Any]) -> None:
        assert self.store is not None
        stored = self.store.get_run(state["run_id"])
        if stored is not None and stored.get("status") in self._EXTERNAL_TERMINAL_STATUSES:
            self._preserve_external_terminal(state, stored)
        failure = escalation_failure_updates(state)
        if failure:
            state.update(failure)
            self._terminal(state, "failed")
        state["updated_at"] = self._now()
        durable = {k: v for k, v in state.items() if k != "rendered_files"}
        self.store.save_run(durable)

    @staticmethod
    def public_claim(claim: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in claim.items() if key != "connector_id"}

    def _state_for_job(self, job: dict[str, Any], *, initial_evidence: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        job_id = job["job_id"]
        repository = self._repository(job)
        narrowed = dict(job["narrowed_location"])
        seed = {
            "run_id": job_id,
            "tenant_id": "connector",
            "trigger": {"kind": "connector_job", "received_at": self._now()},
            "repository": repository,
            "commit_sha": job["commit_sha"],
            "target_environment": job.get("sandbox_profile"),
            "delivery_mode": "draft_pr",
        }
        state = dict(initial_run_state(seed, sandbox_mode="connector"))
        state["narrowed_location"] = narrowed
        state["evidence"] = [
            redact_evidence_item(
                {
                    "evidence_id": f"job-context:{job_id}",
                    "kind": "other",
                    "source": {"system": "other", "ref": job_id},
                    "summary": "narrowed_location=" + json.dumps(narrowed, sort_keys=True),
                    "redacted": False,
                    "provenance": {"collector": "dispatch", "query": "connector job context"},
                    "collected_at": self._now(),
                }
            ),
            *self._sanitize_initial_evidence(initial_evidence or []),
        ]
        state["dispatch"] = {
            # Snapshot operator selection at intake so retries/restarts cannot
            # silently switch fixture sets when process configuration changes.
            **secret_fixture_args(),
            "stage": "create_sandbox",
            "pending_action": None,
            "processed_actions": {},
            "lease_ttl_seconds": int(job.get("lease_ttl_seconds") or 0),
            "last_activity_at": self._now(),
        }
        return state

    @state_transaction
    def intake(
        self,
        job_envelope: dict[str, Any],
        *,
        tenant_id: str | None = None,
        initial_evidence: list[dict[str, Any]] | None = None,
        ownership: dict[str, str] | None = None,
        link: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        get_schemas().validate_envelope(job_envelope)
        if job_envelope.get("kind") != "job":
            raise OrchestrationError("job intake requires a job envelope")
        job = job_envelope["payload"]
        job_id = job["job_id"]
        existing = self.jobs.get(job_id)
        if existing is None:
            assert self.store is not None
            persisted = self.store.get_run(job_id)
            if persisted is not None and isinstance(persisted.get("dispatch"), dict):
                existing = persisted
                self.jobs[job_id] = existing
        if existing is not None:
            if (tenant_id and existing.get("tenant_id") != tenant_id) or (
                ownership
                and any(existing.get(key) != value for key, value in ownership.items())
            ):
                raise OrchestrationError("job_id belongs to a different tenant")
            synced = self._sync_external_terminal(existing)
            if synced is not None:
                self._save(existing)
                return {"messages": synced, "idempotent_replay": True}
            if existing.get("dispatch", {}).get("patch_payloads_omitted"):
                return {"messages": [self._lost_patch_context(existing)], "idempotent_replay": True}
            pending = existing.get("dispatch", {}).get("pending_action")
            messages = [pending] if pending else []
            return {"messages": messages, "idempotent_replay": True}

        state = self._state_for_job(job, initial_evidence=initial_evidence)
        if tenant_id:
            state["tenant_id"] = tenant_id
        if ownership:
            state.update(ownership)
        if link:
            # Ties this run to the ingest record that spawned it (same incident, one visible run).
            state.update({k: v for k, v in link.items() if k in {"failure_fingerprint", "incident_run_id"}})
        self.jobs[job_id] = state
        action = self._issue_action(state, "create_sandbox", self._create_args(state))
        self._save(state)
        return {"messages": [action], "idempotent_replay": False}

    @state_transaction
    def tenant_jobs(self, tenant_id: str) -> list[dict[str, Any]]:
        active: list[dict[str, Any]] = []
        for state in self.jobs.values():
            if state.get("tenant_id") != tenant_id:
                continue
            synced = self._sync_external_terminal(state)
            if synced is not None:
                self._save(state)
            if (
                state.get("dispatch", {}).get("stage") != "terminal"
                and state.get("dispatch", {}).get("pending_action") is not None
            ):
                active.append(state)
        return active

    @state_transaction
    def next_tenant_action(
        self, tenant_id: str, connector_id: str, ownership: dict[str, str] | None = None
    ) -> dict[str, Any]:
        for state in sorted(self.tenant_jobs(tenant_id), key=lambda item: item.get("created_at") or item["run_id"]):
            if ownership and any(
                state.get(key) != value for key, value in ownership.items()
            ):
                continue
            claim = self._claim_action(state, connector_id)
            if claim:
                return {"messages": [state["dispatch"]["pending_action"]], "pending": True,
                        "claim": self.public_claim(claim)}
        return {"messages": [], "pending": False}

    @state_transaction
    def claim_action(self, state: dict[str, Any], connector_id: str | None = None) -> dict[str, Any] | None:
        """Persist a claim bound to the currently pending action before returning it."""
        state = self.jobs.get(state["run_id"], state)
        return self._claim_action(state, connector_id)

    def _claim_action(self, state: dict[str, Any], connector_id: str | None) -> dict[str, Any] | None:
        if not self._is_active_dispatch_state(state):
            return None
        dispatch = state["dispatch"]
        action = dispatch["pending_action"]
        now = self.clock().astimezone(timezone.utc)
        prior = dispatch.get("claim")
        if prior and prior.get("action_id") == action["payload"]["action_id"]:
            expiry = datetime.fromisoformat(str(prior["lease_expires_at"]).replace("Z", "+00:00"))
            if now < expiry:
                if prior.get("connector_id") != connector_id:
                    return None
                return prior
            self._expire_lease(state)
            return None
        ttl = max(1, int(dispatch.get("lease_ttl_seconds") or 60))
        deadline = datetime.fromisoformat(str(state["budget_snapshot"]["deadline_at"]).replace("Z", "+00:00"))
        action_deadline = min(deadline, now + timedelta(seconds=1800))
        claim = {
            "job_id": state["run_id"],
            "claim_id": str(uuid.uuid4()),
            "connector_id": connector_id,
            "action_id": action["payload"]["action_id"],
            "renewal_sequence": 0,
            "lease_ttl_seconds": ttl,
            "action_deadline_at": action_deadline.isoformat().replace("+00:00", "Z"),
            "job_deadline_at": deadline.isoformat().replace("+00:00", "Z"),
            "lease_expires_at": min(now + timedelta(seconds=ttl), action_deadline).isoformat().replace("+00:00", "Z"),
        }
        dispatch["claim"] = claim
        self._save(state)
        return claim

    @state_transaction
    def renew_action_lease(
        self, tenant_id: str, job_id: str, request: dict[str, Any], connector_id: str | None = None
    ) -> dict[str, Any]:
        state = self.jobs.get(job_id)
        if state is None or state.get("tenant_id") != tenant_id:
            raise OrchestrationError("tenant does not own job")
        dispatch = state["dispatch"]
        claim = dispatch.get("claim")
        now = self.clock().astimezone(timezone.utc)
        completed = dispatch.get("processed_actions", {}).get(request.get("action_id"), {})
        if (self._is_active_dispatch_state(state) and claim
                and claim.get("connector_id") == connector_id
                and completed.get("claim_id") == request.get("claim_id")
                and completed.get("connector_id") == connector_id
                and completed.get("claim_id") is not None
                and not self._lease_is_expired(state, now)):
            # Deny the stale renewal without extending anything. The same owner
            # may adopt the already-committed claim while its result is in transit.
            raise ActionCompleted(self.public_claim(claim))
        if (not self._is_active_dispatch_state(state) or not claim
                or (connector_id is not None and claim.get("connector_id") != connector_id)
                or request.get("claim_id") != claim.get("claim_id")
                or request.get("action_id") != claim.get("action_id")
                or request.get("action_id") != dispatch["pending_action"]["payload"]["action_id"]):
            raise OrchestrationError("claim is stale, expired, or no longer active")
        expiry = datetime.fromisoformat(str(claim["lease_expires_at"]).replace("Z", "+00:00"))
        deadline = datetime.fromisoformat(str(claim["action_deadline_at"]).replace("Z", "+00:00"))
        if now >= expiry or now >= deadline:
            self._expire_lease(state)
            raise OrchestrationError("claim lease or action deadline expired")
        sequence = request.get("renewal_sequence")
        if not isinstance(sequence, int) or isinstance(sequence, bool) or sequence < 1:
            raise OrchestrationError("renewal_sequence must be a positive integer")
        current_sequence = int(claim.get("renewal_sequence", 0))
        if sequence == current_sequence:
            return dict(claim)
        if sequence != current_sequence + 1:
            raise OrchestrationError("renewal_sequence is stale or skipped")
        ttl = max(1, int(dispatch.get("lease_ttl_seconds") or 60))
        claim["renewal_sequence"] = sequence
        claim["lease_expires_at"] = min(now + timedelta(seconds=ttl), deadline).isoformat().replace("+00:00", "Z")
        dispatch["last_activity_at"] = self._now()
        self._save(state)
        return dict(claim)

    @state_transaction
    def result_tenant(self, job_id: str) -> str | None:
        """Load only a completed job on demand to recover its cleanup response."""
        state = self.jobs.get(job_id)
        if state is None:
            assert self.store is not None
            persisted = self.store.get_run(job_id)
            dispatch = (persisted or {}).get("dispatch") or {}
            if dispatch.get("stage") == "terminal" and dispatch.get("terminal_message"):
                state = persisted
                self.jobs[job_id] = state
        return state.get("tenant_id") if state is not None else None

    @state_transaction
    def job_ownership(self, job_id: str) -> dict[str, Any]:
        self.result_tenant(job_id)
        state = self.jobs.get(job_id) or {}
        return {key: state.get(key) for key in ("tenant_id", "company_id", "client_id")}

    def receive_result(self, result_envelope: dict[str, Any], connector_id: str | None = None) -> dict[str, Any]:
        get_schemas().validate_envelope(result_envelope)
        if result_envelope.get("kind") != "result":
            raise OrchestrationError("result handling requires a result envelope")
        payload = result_envelope["payload"]
        job_id = payload["job_id"]
        action_id = payload["action_id"]
        action_key = (job_id, action_id)
        with self._state_lock:
            self.result_tenant(job_id)
            state = self.jobs.get(job_id)
            if state is None:
                raise OrchestrationError(f"unknown job_id: {job_id}")
            processed = state["dispatch"].get("processed_actions", {}).get(action_id)
            claim = processed or state["dispatch"].get("claim")
            if connector_id is not None and (
                not claim or claim.get("connector_id") != connector_id
            ):
                raise OrchestrationError("connector does not own the active claim")
            if action_key in self._processing_actions:
                raise ResultInProgress("result for action is already being processed")
            if action_id not in state["dispatch"].get("processed_actions", {}):
                self._require_current_action(job_id, action_id)
            snapshot = copy.deepcopy(state)
            self._processing_actions.add(action_key)
        try:
            return self._receive_result_once(snapshot, result_envelope, connector_id)
        finally:
            with self._state_lock:
                self._processing_actions.discard(action_key)

    def _receive_result_once(
        self, live_state: dict[str, Any], result_envelope: dict[str, Any], connector_id: str | None
    ) -> dict[str, Any]:
        state = live_state
        payload = result_envelope["payload"]
        job_id = payload["job_id"]

        dispatch = state["dispatch"]
        completed_claim = dict(dispatch.get("claim") or {})
        action_id = payload["action_id"]
        fingerprint = self._fingerprint(payload)
        processed = dispatch.setdefault("processed_actions", {})
        if action_id in processed:
            if processed[action_id]["fingerprint"] != fingerprint:
                raise OrchestrationError("action_id replayed with a different result payload")
            terminal = dispatch.get("terminal_message")
            return {"messages": [terminal] if terminal else [], "idempotent_replay": True}

        pending = dispatch.get("pending_action")
        if not pending or pending["payload"]["action_id"] != action_id:
            raise OrchestrationError("result does not match the currently leased action")
        if pending["payload"]["verb"] != payload["verb"]:
            raise OrchestrationError("result verb does not match the leased action")

        dispatch["last_activity_at"] = self._now()
        stage = dispatch["stage"]
        failure = escalation_failure_updates(state)
        if failure:
            state.update(failure)
            messages = [self._terminal(state, "failed")]
        elif stage == "destroy_sandbox":
            final_status = "cancelled" if state.get("status") == "cancelled" else "escalated"
            messages = [self._terminal(state, final_status)]
        elif (ext_messages := self._sync_external_terminal(state)) is not None:
            messages = ext_messages
        elif payload["status"] != "ok":
            messages = self._handle_failed_result(state, stage, payload)
        elif stage == "create_sandbox":
            messages = self._after_create(state, payload)
        elif stage == "deploy_initial":
            self._record_rendered_files(state, payload)
            messages = [self._issue_action(state, "observe_failure", {"timeout_seconds": self._capped_timeout(90)})]
        elif stage == "refresh_patch_input":
            self._record_rendered_files(state, payload)
            if not self.patch_store.get_manifests(job_id):
                state["status"] = "escalated"
                state["terminal_reason"] = "patch_input_unavailable"
                messages = [self._terminal(state, "escalated")]
            else:
                messages = self._prepare_patch(state)
        elif stage == "observe_failure":
            messages = self._after_observe(state, payload)
        elif stage == "deploy_patch":
            # Every patched deploy is the original commit plus patch files, so a
            # retry must start from the original render, not this patched one.
            self._record_rendered_files(state, payload, patch_input=False)
            try:
                validation_args = self._validation_args(state)
            except ValueError:
                state["status"] = "failed_closed"
                state["terminal_reason"] = "validation_identity_unavailable"
                messages = [self._terminal(state, "failed")]
            else:
                messages = [self._issue_action(state, "run_validation", validation_args)]
        elif stage == "run_validation":
            result = payload.get("result") or {}
            if result.get("passed") is False or result.get("fail_closed") is True:
                messages = self._handle_failed_result(state, stage, payload, reason="validation_failed")
            else:
                state["validation_results"] = list(state.get("validation_results") or []) + [result]
                messages = [
                    self._issue_action(
                        state,
                        "finalize_result",
                        {"notes": "dispatch orchestrator finalized validated result", "require_patch": True},
                    )
                ]
        elif stage == "finalize_result":
            finalized = payload.get("result") or {}
            if finalized.get("result_id"):
                state["result_id"] = finalized["result_id"]
            if finalized.get("record"):
                state["validated_fix_record"] = finalized["record"]
            original_budget = dict(state["budget_snapshot"])
            self._begin_publication(state, action_id)
            try:
                if (state.get("fix_loop") or {}).get("final_patch_id"):
                    self._publish_fix_loop_patch(state)
                else:
                    self._run_node(self.hooks.publish, state)
            finally:
                state["budget_snapshot"] = original_budget
            state["dispatch"]["publication"]["status"] = "completed"
            final_status = "fix_finalized"
            if state.get("status") == "failed_closed":
                final_status = "failed"
            elif state.get("status") == "escalated":
                final_status = "escalated"
            messages = [self._terminal(state, final_status)]
        elif stage == fix_loop_mode.VERB:
            messages = self._after_fix_loop(state, payload)
        else:
            raise OrchestrationError(f"unsupported pending stage: {stage}")

        processed[action_id] = {
            "fingerprint": fingerprint, "at": self._now(),
            "claim_id": completed_claim.get("claim_id"),
            "connector_id": completed_claim.get("connector_id"),
        }
        return self._commit_result(state, action_id, messages, connector_id)

    def _require_current_action(self, job_id: str, action_id: str) -> dict[str, Any]:
        current = self.jobs.get(job_id)
        if current is None or not self._is_active_dispatch_state(current):
            raise OrchestrationError("job became terminal while result was being processed")
        pending = current["dispatch"].get("pending_action")
        if not pending or pending["payload"]["action_id"] != action_id:
            raise OrchestrationError("action changed while result was being processed")
        if self._lease_is_expired(current, self.clock().astimezone(timezone.utc)):
            self._expire_lease(current)
            raise OrchestrationError("result processing exceeded the action lease or deadline")
        return current

    @state_transaction
    def _begin_publication(self, state: dict[str, Any], action_id: str) -> None:
        current = self._require_current_action(state["run_id"], action_id)
        if current["dispatch"].get("publication"):
            current["status"] = "failed_closed"
            current["terminal_reason"] = "publication_outcome_unknown"
            self._terminal(current, "failed")
            self._save(current)
            raise OrchestrationError("publication was already started; reconcile its outcome")
        intent = {"action_id": action_id, "status": "started"}
        current["dispatch"]["publication"] = intent
        self._save(current)
        self._require_current_action(state["run_id"], action_id)
        state["dispatch"]["publication"] = dict(intent)
        claim = current["dispatch"].get("claim")
        if claim:
            state["budget_snapshot"]["deadline_at"] = min(
                claim["lease_expires_at"], claim["action_deadline_at"], claim["job_deadline_at"]
            )

    @state_transaction
    def _commit_result(
        self, state: dict[str, Any], action_id: str,
        messages: list[dict[str, Any]], connector_id: str | None,
    ) -> dict[str, Any]:
        job_id = state["run_id"]
        self._require_current_action(job_id, action_id)
        if state["dispatch"].get("pending_action") is not None and connector_id is not None:
            self._claim_action(state, connector_id)
        else:
            self._save(state)
        # Persistence can take time. Do not replace live state after its lease expired.
        self._require_current_action(job_id, action_id)
        self.jobs[job_id] = state
        response = {"messages": messages, "idempotent_replay": False}
        if messages and messages[0].get("kind") == "action":
            response["claim"] = state["dispatch"].get("claim")
        return response

    @state_transaction
    def reap_expired(self, *, now: datetime | None = None) -> list[dict[str, Any]]:
        """Terminalize silent jobs whose connector lease has expired."""
        current = (now or self.clock()).astimezone(timezone.utc)
        terminals: list[dict[str, Any]] = []
        terminals.extend(getattr(self._state_lock, "refresh_terminals", []))  # Vercel mode
        for state in list(self.jobs.values()):
            if not self._is_active_dispatch_state(state):
                continue
            if not self._lease_is_expired(state, current):
                continue
            terminals.append(self._expire_lease(state))
        return terminals

    def _issue_action(self, state: dict[str, Any], verb: str, args: dict[str, Any]) -> dict[str, Any]:
        failure = escalation_failure_updates(state)
        if failure:
            state.update(failure)
            return self._terminal(state, "failed")
        if verb not in ALLOWED_VERBS:
            raise OrchestrationError(f"unsupported action verb: {verb}")
        halt = check_budgets(state, node=verb)
        if halt is not None:
            state["status"] = halt["terminal"]
            state["terminal_reason"] = halt["reason_code"]
            return self._terminal(state, "failed" if halt["terminal"] == "failed_closed" else "escalated")
        job_id = state["run_id"]
        payload = {"job_id": job_id, "action_id": str(uuid.uuid4()), "verb": verb, "args": args}
        action = self._envelope(job_id=job_id, kind="action", payload=payload)
        dispatch = state["dispatch"]
        dispatch["pending_action"] = action
        dispatch.pop("claim", None)
        dispatch["stage"] = {
            "create_sandbox": "create_sandbox",
            "deploy_revision": "deploy_initial" if dispatch.get("stage") == "create_sandbox" else "deploy_patch",
            "observe_failure": "observe_failure",
            "run_validation": "run_validation",
            "finalize_result": "finalize_result",
            "destroy_sandbox": "destroy_sandbox",
        }.get(verb, verb)
        if state.get("status") not in self._EXTERNAL_TERMINAL_STATUSES:
            state["status"] = "running"
        return action

    def _terminal(self, state: dict[str, Any], final_status: str) -> dict[str, Any]:
        failure = escalation_failure_updates(state)
        if failure:
            state.update(failure)
            final_status = "failed"
        payload = {
            "job_id": state["run_id"],
            "final_status": final_status,
            "instructions": "discard_local_copy",
        }
        terminal = self._envelope(job_id=state["run_id"], kind="terminal", payload=payload)
        state["dispatch"]["terminal_message"] = terminal
        state["dispatch"]["pending_action"] = None
        state["dispatch"]["stage"] = "terminal"
        state["dispatch"].pop("patch_payloads_omitted", None)
        state["status"] = "success_draft_pr_ready" if final_status == "fix_finalized" else state.get("status", "failed_closed")
        if final_status != "fix_finalized" and state.get("terminal_reason") is None:
            state["terminal_reason"] = "dispatch_terminal"
        if self.patch_store is not None:
            self.patch_store.purge(state["run_id"])
        # Publication has finished (or the job has stopped). Drop raw output
        # copies too, including rejected proposals and finalized patch records.
        for key in ("candidate_patches", "validated_fix_record"):
            if key in state:
                state[key] = without_patch_content(state[key])
        return terminal

    def _create_args(self, state: dict[str, Any]) -> dict[str, Any]:
        return {
            **({"secret_fixture_set": state["dispatch"]["secret_fixture_set"]}
               if state["dispatch"].get("secret_fixture_set") else {}),
            "run_id": state["run_id"],
            "tenant_id": state["tenant_id"],
            "repository": state["repository"],
            "commit_sha": state["commit_sha"],
        }

    @staticmethod
    def _capped_timeout(requested: int) -> int:
        return max(1, min(requested, int(sandbox_http_timeout_seconds())))

    @staticmethod
    def _deploy_args(state: dict[str, Any], patch: dict[str, Any] | None = None) -> dict[str, Any]:
        manifests = state.get("manifests") or {}
        args: dict[str, Any] = {
            "repository_sha": state["commit_sha"],
            "manifests": {"type": manifests.get("type", "yaml"), "path": manifests.get("path", "deploy/manifests")},
            "wait_seconds": Orchestrator._capped_timeout(60),
        }
        if patch:
            files = [
                {"path": item["path"], "content": item["content"]}
                for item in patch.get("files") or []
                if item.get("action") != "delete" and isinstance(item.get("content"), str)
            ]
            if files:
                args["patch"] = {"files": files}
            elif isinstance(patch.get("unified_diff"), str) and patch["unified_diff"].strip():
                args["patch"] = {"unified_diff": patch["unified_diff"]}
        return args

    def _after_create(self, state: dict[str, Any], payload: dict[str, Any]) -> list[dict[str, Any]]:
        result = payload.get("result") or {}
        state["sandbox_id"] = result.get("sandbox_id")
        state["sandbox_backend"] = result.get("cluster_backend")
        refused = simulation_refusal(backend=state["sandbox_backend"])
        if refused:
            state["errors"] = list(state.get("errors") or []) + [{"code": SIMULATION_ERROR, "message": refused, "retryable": False}]
            state["status"] = "failed_closed"
            state["terminal_reason"] = SIMULATION_ERROR
            return [self._terminal(state, "failed")]
        return [self._issue_action(state, "deploy_revision", self._deploy_args(state))]

    @staticmethod
    def _validation_args(state: dict[str, Any]) -> dict[str, Any]:
        signature = state.get("failure_signature") or {}
        plan: dict[str, Any] = {
            "commands": [],
            "health_checks": [
                {"type": "rollout", "resource": rollout_resource(signature), "mandatory": True, "timeout_seconds": Orchestrator._capped_timeout(60)},
                {"type": "signature_absent", "mandatory": True, "timeout_seconds": Orchestrator._capped_timeout(60)},
            ],
        }
        if signature.get("key"):
            plan["compare_to_signature_key"] = signature["key"]
        return {"plan": plan}

    def _record_rendered_files(
        self, state: dict[str, Any], payload: dict[str, Any], *, patch_input: bool = True
    ) -> None:
        result = payload.get("result") or {}
        fidelity = result.get("fidelity") or {}
        report = fidelity.get("secret_coverage") if isinstance(fidelity, dict) else None
        if isinstance(report, dict) and state.get("dispatch", {}).get("stage") == "deploy_initial":
            state["secret_coverage"] = report
        rendered = result.get("rendered_files")
        if isinstance(rendered, list) and patch_input:
            assert self.patch_store is not None
            self.patch_store.save_manifests(state["run_id"], rendered)
            state["dispatch"]["requires_patch_input"] = True
            if state["dispatch"].get("stage") == "deploy_initial":
                # Save only this bounded, redacted copy before observation.
                # Restart may lose patch bytes, but must not lose safety context.
                state["evidence"] = list(state.get("evidence") or []) + self._rendered_diagnosis_evidence(state)

    @staticmethod
    def _redact_value(value: Any) -> Any:
        """Redact string leaves before connector observations reach run state."""
        if isinstance(value, str):
            return redact_text(value)[0]
        if isinstance(value, list):
            return [Orchestrator._redact_value(item) for item in value]
        if isinstance(value, dict):
            return redact_value(value)
        return value

    def _sanitize_initial_evidence(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Accept bridge-only evidence defensively; it never enters the public job envelope."""
        sanitized: list[dict[str, Any]] = []
        for index, item in enumerate(items[:MAX_ITEMS]):
            if not isinstance(item, dict):
                continue
            source = item.get("source") if isinstance(item.get("source"), dict) else {}
            provenance = item.get("provenance") if isinstance(item.get("provenance"), dict) else {}
            candidate: dict[str, Any] = {
                "evidence_id": str(item.get("evidence_id") or f"bridge-evidence:{index}"),
                "kind": str(item.get("kind") or "other"),
                "source": {"system": str(source.get("system") or "other")},
                "redacted": False,
                "provenance": {
                    "collector": str(provenance.get("collector") or "ingest-bridge"),
                    "query": str(provenance.get("query") or "same-process ingest evidence"),
                },
                "collected_at": str(item.get("collected_at") or self._now()),
            }
            if isinstance(source.get("ref"), str):
                candidate["source"]["ref"] = source["ref"]
            for key in ("summary", "content_excerpt"):
                if isinstance(item.get(key), str):
                    candidate[key] = item[key]
            sanitized.append(redact_evidence_item(candidate))
        return bounded_evidence(sanitized)

    @staticmethod
    def _path_is_in_scope(path: str, narrowed_path: str) -> bool:
        narrowed = narrowed_path.strip("/") or "."
        candidate = path.strip("/")
        if ".." in path.replace("\\", "/").split("/") or path.startswith(("/", "\\")):
            return False
        return narrowed == "." or candidate == narrowed or candidate.startswith(narrowed + "/")

    def _rendered_diagnosis_evidence(self, state: dict[str, Any]) -> list[dict[str, Any]]:
        """Expose only bounded, redacted manifest excerpts to diagnosis."""
        narrowed = str((state.get("narrowed_location") or {}).get("file_path") or ".")
        evidence: list[dict[str, Any]] = []
        assert self.patch_store is not None
        for index, item in enumerate(self.patch_store.get_manifests(state["run_id"])):
            if not isinstance(item, dict):
                continue
            path = item.get("path")
            content = item.get("content")
            if not isinstance(path, str) or not isinstance(content, str) or not self._path_is_in_scope(path, narrowed):
                continue
            safe_content = redact_manifest(content)
            evidence.append(
                redact_evidence_item(
                    {
                        "evidence_id": f"rendered-file:{state['run_id']}:{index}",
                        "kind": "manifest",
                        "source": {"system": "sandbox", "ref": path},
                        "summary": f"Rendered manifest: {path}",
                        "content_excerpt": safe_content,
                        "redacted": safe_content != content,
                        "provenance": {"collector": "dispatch", "query": "deploy_revision rendered_files"},
                        "collected_at": self._now(),
                    }
                )
            )
            if len(evidence) >= MAX_ITEMS:
                break
        return bounded_evidence(evidence)

    @staticmethod
    def _observation_evidence(action_id: str, result: dict[str, Any]) -> dict[str, Any]:
        """Create connector observation evidence with an honest redaction marker."""
        evidence = redact_evidence_item(
            {
                "evidence_id": f"connector-result:{action_id}",
                "kind": "artifact",
                "summary": json.dumps(result, sort_keys=True),
                # The redaction helper changes this only when it actually redacts text.
                "redacted": redact_value(result) != result,
            }
        )
        evidence["summary"] = json.dumps(redact_value(result), sort_keys=True)
        return bounded_evidence([evidence])[0]

    def _after_observe(self, state: dict[str, Any], payload: dict[str, Any]) -> list[dict[str, Any]]:
        result = payload.get("result") or {}
        signature = redact_value(result.get("signature"))
        state["failure_signature"] = self._redact_value(signature or {})
        state["reproduction_result"] = {
            "reproduced": bool(signature and signature.get("reproduced")),
            "signature_key": (signature or {}).get("key"),
            "message": "connector observation received" if signature else "failure not reproduced in sandbox",
        }
        observation_evidence = self._observation_evidence(payload["action_id"], result)
        state["evidence"] = list(state.get("evidence") or []) + [observation_evidence]
        self._run_node(self.hooks.diagnose, state)
        if state.get("status") in {"escalated", "failed_closed"}:
            return [self._terminal(state, "escalated" if state.get("status") == "escalated" else "failed")]
        state.update(node_secret_coverage_gate(state))
        if state.get("status") == "escalated":
            return [self._terminal(state, "escalated")]
        self._run_node(self.hooks.localize, state)
        if state.get("status") in {"escalated", "failed_closed"}:
            return [self._terminal(state, "escalated" if state.get("status") == "escalated" else "failed")]
        return self._prepare_patch(state)

    def _prepare_patch(self, state: dict[str, Any]) -> list[dict[str, Any]]:
        halt = check_budgets(state, node="patch")
        if halt:
            state["status"] = halt["terminal"]
            state["terminal_reason"] = halt["reason_code"]
            return [self._terminal(state, "escalated")]
        if fix_loop_mode.fix_loop_enabled() and "fix_loop" not in state["dispatch"]:
            loop = self._issue_fix_loop(state)
            if loop is not None:
                return [loop]
        patch_context = dict(state)
        assert self.patch_store is not None
        manifests = self.patch_store.get_manifests(state["run_id"])
        if state["dispatch"].get("requires_patch_input") and not manifests:
            # Rehydration preserves the observation action. Once it completes,
            # reacquire the original revision in the same sandbox before patching.
            action = self._issue_action(state, "deploy_revision", self._deploy_args(state))
            if action["kind"] == "action":
                state["dispatch"]["stage"] = "refresh_patch_input"
            return [action]
        if manifests:
            patch_context["rendered_files"] = manifests
        self._run_node(self.hooks.patch, patch_context)
        patch_context.pop("rendered_files", None)
        state.update(patch_context)
        if state.get("status") in {"escalated", "failed_closed"}:
            return [self._terminal(state, "escalated" if state.get("status") == "escalated" else "failed")]
        active = state.get("active_patch_id")
        patch = next((item for item in state.get("candidate_patches") or [] if item.get("patch_id") == active), None)
        if patch is None:
            state["status"] = "escalated"
            state["terminal_reason"] = "patch_unavailable"
            return [self._terminal(state, "escalated")]
        return [self._issue_action(state, "deploy_revision", self._deploy_args(state, patch))]

    def _handle_failed_result(
        self,
        state: dict[str, Any],
        stage: str,
        payload: dict[str, Any],
        *,
        reason: str | None = None,
    ) -> list[dict[str, Any]]:
        if stage == fix_loop_mode.VERB:
            # Connectors older than contracts-v1.6.0 reject the verb; any failed
            # loop falls back to today's step-by-step flow, which has its own gates.
            state["dispatch"]["fix_loop"] = {
                "outcome": "connector_failed",
                "error_code": str((payload.get("error") or {}).get("code") or payload.get("status")),
            }
            return self._prepare_patch(state)
        if stage == "observe_failure":
            attempts = dict(state.get("attempt_count") or {})
            attempts["diagnosis"] = int(attempts.get("diagnosis") or 0) + 1
            state["attempt_count"] = attempts
            if attempts["diagnosis"] >= int(state.get("budget_snapshot", {}).get("max_diagnosis_attempts") or 1):
                state["status"] = "escalated"
                state["terminal_reason"] = "budget_exhausted"
                return [self._terminal(state, "escalated")]
            return [self._issue_action(state, "observe_failure", {"timeout_seconds": self._capped_timeout(90)})]

        if stage in {"deploy_patch", "run_validation"}:
            # node_patch owns the increment for each generated patch proposal.
            # A connector failure must only compare that count; incrementing
            # here would charge one logical patch attempt twice.
            attempts = state.get("attempt_count") or {}
            if attempts["patch"] >= max_patch_attempts_budget():
                state["status"] = "escalated"
                state["terminal_reason"] = "budget_exhausted"
                return [self._terminal(state, "escalated")]
            state["status"] = "running"
            state["terminal_reason"] = reason
            return self._prepare_patch(state)

        state["status"] = "failed_closed"
        state["terminal_reason"] = reason or f"{stage}_failed"
        state["errors"] = list(state.get("errors") or []) + [
            {
                "code": state["terminal_reason"],
                "message": ((payload.get("error") or {}).get("message") or f"{stage} failed"),
                "retryable": False,
            }
        ]
        return [self._terminal(state, "failed")]

    def _issue_fix_loop(self, state: dict[str, Any]) -> dict[str, Any] | None:
        """One propose_and_validate action; None falls back to the step flow."""
        used = int((state.get("attempt_count") or {}).get("patch") or 0)
        remaining = max_patch_attempts_budget() - used
        try:
            validation_plan = self._validation_args(state)["plan"]
        except ValueError:
            remaining = 0
        args = fix_loop_mode.build_args(
            state,
            manifests=self._deploy_args(state)["manifests"],
            validation_plan=validation_plan if remaining > 0 else {},
            wait_seconds=self._capped_timeout(60),
            max_attempts=remaining,
        )
        if remaining <= 0 or not args["targets"]:
            state["dispatch"]["fix_loop"] = {"outcome": "skipped"}
            return None
        state["dispatch"]["fix_loop"] = {"outcome": "pending", "issued_at": self._now()}
        return self._issue_action(state, fix_loop_mode.VERB, args)

    def _after_fix_loop(self, state: dict[str, Any], payload: dict[str, Any]) -> list[dict[str, Any]]:
        result = payload.get("result") or {}
        status = str(result.get("status") or "unavailable")
        attempts = [dict(item) for item in result.get("attempts") or [] if isinstance(item, dict)]
        deployed = sum(1 for item in attempts if item.get("outcome") in {"validated", "validation_failed", "deploy_failed"})
        counts = dict(state.get("attempt_count") or {"diagnosis": 0, "patch": 0})
        counts["patch"] = int(counts.get("patch") or 0) + deployed
        state["attempt_count"] = counts
        # Outcomes and usage only: the connector never sends rejected patch contents.
        state["fix_loop"] = {
            "status": status,
            "summary": redact_text(str(result.get("summary") or ""))[0][:2000],
            "attempts": attempts,
            "usage": dict(result.get("usage") or {}),
        }
        state["dispatch"]["fix_loop"] = {"outcome": status}
        if status == "unavailable":
            # No model in this connector: today's deterministic template flow.
            return self._prepare_patch(state)
        if status != "validated":
            state["status"] = "escalated"
            state["terminal_reason"] = "fix_loop_declined" if status == "declined" else "fix_loop_not_validated"
            return [self._terminal(state, "escalated")]

        final = result["final"]
        files = [{"path": item["path"], "content": item["content"]} for item in final["patch"]["files"]]
        args = state["dispatch"]["pending_action"]["payload"]["args"]
        violations = fix_loop_mode.recheck(files, args)
        decision = {
            "rule": "connector_fix_loop_recheck",
            "decision": "deny" if violations else "allow",
            "message": "; ".join(v["message"] for v in violations) or "core gates passed on the validated patch",
            "at": self._now(),
        }
        state["policy_decisions"] = list(state.get("policy_decisions") or []) + [decision]
        if violations:
            state["status"] = "escalated"
            state["terminal_reason"] = "fix_loop_recheck_rejected"
            return [self._terminal(state, "escalated")]
        digest = fix_loop_mode.patch_digest(files)
        try:
            assert self.final_patch_store is not None
            self.final_patch_store.save(state["run_id"], files)
        except Exception:  # Missing key or database failure: never continue without the bytes.
            state["status"] = "failed_closed"
            state["terminal_reason"] = "final_patch_unavailable"
            return [self._terminal(state, "failed")]
        patch_id = str(uuid.uuid4())
        diagnosis = state.get("diagnosis") or {}
        hypotheses = diagnosis.get("hypotheses") or []
        state["candidate_patches"] = list(state.get("candidate_patches") or []) + [{
            "patch_id": patch_id,
            "attempt": max(1, counts["patch"]),
            "hypothesis_id": str(diagnosis.get("selected_hypothesis_id")
                                 or (hypotheses[0] if hypotheses else {}).get("hypothesis_id") or "connector-fix-loop"),
            "files": [{"path": item["path"], "action": "modify"} for item in files],
            "rationale": {"summary": state["fix_loop"]["summary"] or "Connector fix loop validated this patch", "evidence_ids": []},
            "policy_status": "allowed",
            "policy_violations": [],
            "created_at": self._now(),
        }]
        state["active_patch_id"] = patch_id
        state["fix_loop"].update({"final_patch_id": patch_id, "digest": digest, "source": final.get("source")})
        state["validation_results"] = list(state.get("validation_results") or []) + [final["validation"]]
        return [self._issue_action(
            state, "finalize_result",
            {"notes": "dispatch orchestrator finalized a connector fix-loop result", "require_patch": True},
        )]

    def _publish_fix_loop_patch(self, state: dict[str, Any]) -> None:
        """Publish with the stored patch bytes; they are never written back into run state."""
        loop = state["fix_loop"]
        try:
            assert self.final_patch_store is not None
            files = self.final_patch_store.load(state["run_id"])
        except Exception:
            files = None
        if not files or fix_loop_mode.patch_digest(files) != loop.get("digest"):
            state["status"] = "failed_closed"
            state["terminal_reason"] = "final_patch_unavailable"
            return
        context = dict(state)
        context["candidate_patches"] = [
            {**patch, "files": [{"path": f["path"], "action": "modify", "content": f["content"]} for f in files]}
            if patch.get("patch_id") == loop["final_patch_id"] else patch
            for patch in state.get("candidate_patches") or []
        ]
        self._run_node(self.hooks.publish, context)
        for key, value in context.items():
            if key != "candidate_patches":
                state[key] = value

    @staticmethod
    def _run_node(node: Node, state: dict[str, Any]) -> None:
        failure = escalation_failure_updates(state)
        if failure:
            state.update(failure)
            return
        updates = node(state)
        if updates:
            state.update(updates)
        state.update(escalation_failure_updates(state))
