from __future__ import annotations

import pytest

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from starlette.testclient import TestClient

from raphael_dispatch.app import create_app
from raphael_dispatch.orchestrator import AgentHooks, OrchestrationError, Orchestrator
from raphael_dispatch.protocol import PROTOCOL_VERSION, get_schemas
from raphael_agent.budgets import max_patch_attempts_budget
from raphael_agent.graph.nodes import node_diagnose, node_localize, node_patch, node_publish_or_escalate
from raphael_agent.store import RunStore


def envelope(kind: str, payload: dict, job_id: str | None = None) -> dict:
    value = {
        "protocol_version": PROTOCOL_VERSION,
        "message_id": str(uuid4()),
        "kind": kind,
        "sent_at": datetime.now(timezone.utc).isoformat(),
        "payload": payload,
    }
    if job_id is not None:
        value["job_id"] = job_id
    return value


def job_envelope(*, lease_ttl_seconds: int = 60) -> dict:
    job_id = str(uuid4())
    return envelope(
        "job",
        {
            "job_id": job_id,
            "repository": {"clone_url": "https://github.com/example/service.git", "name": "service"},
            "commit_sha": "0123456789abcdef0123456789abcdef01234567",
            "narrowed_location": {"file_path": "deploy/deployment.yaml", "line_start": 12},
            "lease_ttl_seconds": lease_ttl_seconds,
        },
        job_id,
    )


def result_for(action: dict, *, status: str = "ok", result: dict | None = None, error: dict | None = None) -> dict:
    payload = {
        "job_id": action["payload"]["job_id"],
        "action_id": action["payload"]["action_id"],
        "verb": action["payload"]["verb"],
        "status": status,
    }
    if result is not None:
        payload["result"] = result
    if error is not None:
        payload["error"] = error
    return envelope("result", payload, action["payload"]["job_id"])


def create_result(job_id: str) -> dict:
    now = datetime.now(timezone.utc).isoformat()
    return {
        "sandbox_id": "sb-1",
        "namespace": "raphael-run",
        "status": "ready",
        "created_at": now,
        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=20)).isoformat(),
        "run_id": job_id,
        "cluster_backend": "mock",
    }


def fidelity() -> dict:
    return {
        "score": 1.0,
        "checklist": {
            "same_commit": True,
            "same_render_path": True,
            "same_image_digest_or_tag": True,
            "equivalent_non_secret_config": True,
            "dependencies_available": True,
        },
        "material_gaps": [],
        "secret_coverage": {
            "format_version": 1,
            "complete": True,
            "truncated": False,
            "references": [],
        },
    }


def deploy_result() -> dict:
    return {
        "sandbox_id": "sb-1",
        "status": "deployed",
        "rendered_artifact_ids": [],
        "fidelity": fidelity(),
        "deployed_at": datetime.now(timezone.utc).isoformat(),
    }


def observe_result() -> dict:
    return {
        "sandbox_id": "sb-1",
        "signature": {
            "class": "service_port_mismatch",
            "key": "probe_port_mismatch:service:8080!=9090",
            "normalized": {
                "reason": "readiness_probe_port",
                "resource_kind": "Deployment",
                "resource_name": "service",
            },
            "reproduced": True,
            "evidence_refs": [{"kind": "artifact", "id": "artifact-1"}],
            "observed_at": datetime.now(timezone.utc).isoformat(),
        },
        "artifact_ids": ["artifact-1"],
    }


def validation_result() -> dict:
    return {
        "sandbox_id": "sb-1",
        "passed": True,
        "checks": [{"name": "rollout", "kind": "rollout", "status": "passed", "duration_ms": 1}],
        "fail_closed": False,
        "full_validation": True,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }


def fake_diagnose(state: dict) -> dict:
    attempts = dict(state.get("attempt_count") or {})
    attempts["diagnosis"] = int(attempts.get("diagnosis") or 0) + 1
    return {
        "status": "running",
        "attempt_count": attempts,
        "diagnosis": {
            "classification": {"category": "supported", "failure_class": "probe_misconfiguration", "blocked_reason": None},
            "hypotheses": [],
            "selected_hypothesis_id": "hyp-probe-port",
            "confidence": 0.95,
            "confidence_threshold": 0.7,
        },
    }


def fake_localize(_: dict) -> dict:
    return {"localization_result": {"status": "localized", "candidates": []}}


def fake_publish(_: dict) -> dict:
    return {"status": "success_draft_pr_ready", "terminal_reason": "draft_pr_dry_run", "publish": {"ok": True, "dry_run": True}}


def fake_patch(state: dict) -> dict:
    attempts = dict(state.get("attempt_count") or {})
    attempts["patch"] = int(attempts.get("patch") or 0) + 1
    return {
        "status": "running",
        "attempt_count": attempts,
        "candidate_patches": [{"patch_id": f"patch-{attempts['patch']}", "policy_status": "allowed", "files": [{"path": "deploy/deployment.yaml", "content": "port: 8080\n"}]}],
        "active_patch_id": f"patch-{attempts['patch']}",
    }


def make_orchestrator(tmp_path: Path, *, clock=None) -> Orchestrator:
    return Orchestrator(
        store=RunStore(tmp_path),
        hooks=AgentHooks(diagnose=fake_diagnose, localize=fake_localize, patch=fake_patch, publish=fake_publish),
        clock=clock,
    )


def test_default_hooks_reuse_agent_nodes() -> None:
    hooks = AgentHooks()
    assert hooks.diagnose is node_diagnose
    assert hooks.localize is node_localize
    assert hooks.patch is node_patch
    assert hooks.publish is node_publish_or_escalate


def test_observation_evidence_is_marked_redacted_only_after_real_redaction() -> None:
    redacted = Orchestrator._observation_evidence(
        "observe-secret",
        {
            "signature": {"key": "probe_port_mismatch:service:8080!=9090"},
            "detail": "token: SUPERSECRETVALUE123",
        },
    )
    assert redacted["redacted"] is True
    assert "SUPERSECRETVALUE123" not in redacted["summary"]
    assert "generic_api_key" in redacted["redaction_notes"]

    clean = Orchestrator._observation_evidence(
        "observe-clean", {"signature": {"key": "probe_port_mismatch:service:8080!=9090"}}
    )
    assert clean["redacted"] is False


def test_rendered_diagnosis_evidence_is_bounded_scoped_and_redacted(tmp_path: Path) -> None:
    orchestrator = make_orchestrator(tmp_path)
    state = {
        "run_id": "run-rendered",
        "narrowed_location": {"file_path": "deploy/app.yaml"},
        "rendered_files": [
            {"path": "deploy/app.yaml", "content": "token: SUPERSECRETVALUE123\n" + "x" * 20_000},
            {"path": "deploy/other.yaml", "content": "token: OUT_OF_SCOPE_SECRET"},
        ],
    }

    orchestrator.patch_store.save_manifests(state["run_id"], state.pop("rendered_files"))
    evidence = orchestrator._rendered_diagnosis_evidence(state)

    assert len(evidence) == 1
    assert evidence[0]["source"]["ref"] == "deploy/app.yaml"
    assert evidence[0]["redacted"] is True
    assert "SUPERSECRETVALUE123" not in evidence[0]["content_excerpt"]
    assert "OUT_OF_SCOPE_SECRET" not in str(evidence)
    assert len(evidence[0]["content_excerpt"]) <= 16_000


def test_successful_multistep_job_reaches_fix_finalized(tmp_path: Path) -> None:
    orchestrator = make_orchestrator(tmp_path)
    job = job_envelope()
    messages = orchestrator.intake(job)["messages"]
    assert messages[0]["kind"] == "action"
    assert messages[0]["payload"]["verb"] == "create_sandbox"

    action = messages[0]
    messages = orchestrator.receive_result(result_for(action, result=create_result(job["payload"]["job_id"]))) ["messages"]
    assert messages[0]["payload"]["verb"] == "deploy_revision"
    messages = orchestrator.receive_result(result_for(messages[0], result=deploy_result()))["messages"]
    assert messages[0]["payload"]["verb"] == "observe_failure"
    messages = orchestrator.receive_result(result_for(messages[0], result=observe_result()))["messages"]
    assert messages[0]["payload"]["verb"] == "deploy_revision"
    messages = orchestrator.receive_result(result_for(messages[0], result=deploy_result()))["messages"]
    assert messages[0]["payload"]["verb"] == "run_validation"
    messages = orchestrator.receive_result(result_for(messages[0], result=validation_result()))["messages"]
    assert messages[0]["payload"]["verb"] == "finalize_result"
    messages = orchestrator.receive_result(result_for(messages[0]))["messages"]
    assert messages[0]["kind"] == "terminal"
    assert messages[0]["payload"]["final_status"] == "fix_finalized"


def test_required_secret_gap_escalates_before_patch(tmp_path: Path) -> None:
    orchestrator = make_orchestrator(tmp_path)
    job = job_envelope()
    action = orchestrator.intake(job)["messages"][0]
    action = orchestrator.receive_result(result_for(action, result=create_result(job["payload"]["job_id"]))) ["messages"][0]
    deploy = deploy_result()
    deploy["fidelity"]["secret_coverage"] = {
        "format_version": 1,
        "complete": True,
        "truncated": False,
        "references": [{"workload_kind": "Deployment", "workload_name": "api", "namespace": "raphael-run", "source": "secretKeyRef", "secret_name": "payments-db", "key": "PASSWORD", "optional": False, "status": "missing_key"}],
    }
    action = orchestrator.receive_result(result_for(action, result=deploy))["messages"][0]
    terminal = orchestrator.receive_result(result_for(action, result=observe_result()))["messages"][0]

    assert terminal["kind"] == "terminal"
    assert terminal["payload"]["final_status"] == "escalated"
    state = orchestrator.jobs[job["payload"]["job_id"]]
    assert state["terminal_reason"] == "unresolved_secret_dependency"
    assert state["attempt_count"]["patch"] == 0


def test_patch_attempt_budget_escalates_without_looping(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("RAPHAEL_MAX_PATCH_ATTEMPTS", "1")
    orchestrator = make_orchestrator(tmp_path)
    job = job_envelope()
    action = orchestrator.intake(job)["messages"][0]
    action = orchestrator.receive_result(result_for(action, result=create_result(job["payload"]["job_id"]))) ["messages"][0]
    action = orchestrator.receive_result(result_for(action, result=deploy_result()))["messages"][0]
    action = orchestrator.receive_result(result_for(action, result=observe_result()))["messages"][0]
    failed = result_for(action, status="failed", error={"code": "internal_error", "message": "deploy rejected"})
    messages = orchestrator.receive_result(failed)["messages"]
    assert len(messages) == 1
    assert messages[0]["kind"] == "terminal"
    assert messages[0]["payload"]["final_status"] == "escalated"
    assert orchestrator.jobs[job["payload"]["job_id"]]["attempt_count"]["patch"] == 1
    assert max_patch_attempts_budget() == 1


def test_two_failed_patch_attempts_do_not_exhaust_three_attempt_budget(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("RAPHAEL_MAX_PATCH_ATTEMPTS", "3")
    orchestrator = make_orchestrator(tmp_path)
    job = job_envelope()
    action = orchestrator.intake(job)["messages"][0]
    action = orchestrator.receive_result(result_for(action, result=create_result(job["payload"]["job_id"]))) ["messages"][0]
    action = orchestrator.receive_result(result_for(action, result=deploy_result()))["messages"][0]
    action = orchestrator.receive_result(result_for(action, result=observe_result()))["messages"][0]

    action = orchestrator.receive_result(
        result_for(action, status="failed", error={"code": "internal_error", "message": "first deploy rejected"})
    )["messages"][0]
    assert action["kind"] == "action"
    assert action["payload"]["verb"] == "deploy_revision"

    action = orchestrator.receive_result(
        result_for(action, status="failed", error={"code": "internal_error", "message": "second deploy rejected"})
    )["messages"][0]
    assert action["kind"] == "action"
    assert action["payload"]["verb"] == "deploy_revision"
    assert orchestrator.jobs[job["payload"]["job_id"]]["attempt_count"]["patch"] == 3
    assert max_patch_attempts_budget() == 3


def test_diagnosis_failures_count_once_and_exhaust_existing_budget(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("RAPHAEL_MAX_DIAGNOSIS_ATTEMPTS", "2")
    orchestrator = make_orchestrator(tmp_path)
    job = job_envelope()
    action = orchestrator.intake(job)["messages"][0]
    action = orchestrator.receive_result(result_for(action, result=create_result(job["payload"]["job_id"]))) ["messages"][0]
    action = orchestrator.receive_result(result_for(action, result=deploy_result()))["messages"][0]

    action = orchestrator.receive_result(
        result_for(action, status="failed", error={"code": "timeout", "message": "observation timed out"})
    )["messages"][0]
    assert action["kind"] == "action"
    assert action["payload"]["verb"] == "observe_failure"

    terminal = orchestrator.receive_result(
        result_for(action, status="failed", error={"code": "timeout", "message": "observation timed out again"})
    )["messages"][0]
    assert terminal["kind"] == "terminal"
    assert terminal["payload"]["final_status"] == "escalated"
    assert orchestrator.jobs[job["payload"]["job_id"]]["attempt_count"]["diagnosis"] == 2

def test_existing_http_timeout_env_caps_actions(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("RAPHAEL_SANDBOX_HTTP_TIMEOUT", "7")
    orchestrator = make_orchestrator(tmp_path)
    job = job_envelope()
    action = orchestrator.intake(job)["messages"][0]
    action = orchestrator.receive_result(result_for(action, result=create_result(job["payload"]["job_id"]))) ["messages"][0]
    assert action["payload"]["args"]["wait_seconds"] == 7
    action = orchestrator.receive_result(result_for(action, result=deploy_result()))["messages"][0]
    assert action["payload"]["args"]["timeout_seconds"] == 7


def test_replayed_result_is_noop(tmp_path: Path) -> None:
    orchestrator = make_orchestrator(tmp_path)
    job = job_envelope()
    action = orchestrator.intake(job)["messages"][0]
    result = result_for(action, result=create_result(job["payload"]["job_id"]))
    first = orchestrator.receive_result(result)
    second = orchestrator.receive_result(result)
    assert first["idempotent_replay"] is False
    assert second == {"messages": [], "idempotent_replay": True}


def test_concurrent_duplicate_result_runs_transition_once(tmp_path: Path) -> None:
    orchestrator = make_orchestrator(tmp_path)
    job = job_envelope()
    action = orchestrator.intake(job)["messages"][0]
    result = result_for(action, result=create_result(job["payload"]["job_id"]))
    entered = threading.Event()
    release = threading.Event()
    original = orchestrator._after_create
    calls = 0

    def slow_after_create(state, payload):
        nonlocal calls
        calls += 1
        entered.set()
        assert release.wait(timeout=5)
        return original(state, payload)

    orchestrator._after_create = slow_after_create
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(orchestrator.receive_result, result)
        assert entered.wait(timeout=5)
        with pytest.raises(OrchestrationError, match="already being processed"):
            orchestrator.receive_result(result)
        release.set()
        response = first.result(timeout=5)

    assert calls == 1
    assert response["messages"][0]["payload"]["verb"] == "deploy_revision"


def test_expired_claim_cannot_commit_after_slow_result(tmp_path: Path) -> None:
    current = [datetime(2026, 8, 27, tzinfo=timezone.utc)]
    orchestrator = make_orchestrator(tmp_path, clock=lambda: current[0])
    job = job_envelope(lease_ttl_seconds=30)
    action = orchestrator.intake(job, tenant_id="tenant-a")["messages"][0]
    state = orchestrator.jobs[job["payload"]["job_id"]]
    claim = orchestrator.claim_action(state, "connector-a")
    result = result_for(action, result=create_result(job["payload"]["job_id"]))
    entered = threading.Event()
    release = threading.Event()
    original = orchestrator._after_create

    def slow_after_create(state, payload):
        entered.set()
        assert release.wait(timeout=5)
        return original(state, payload)

    orchestrator._after_create = slow_after_create
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(orchestrator.receive_result, result, "connector-a")
        assert entered.wait(timeout=5)
        current[0] += timedelta(seconds=31)
        assert len(orchestrator.reap_expired()) == 1
        release.set()
        with pytest.raises(OrchestrationError, match="became terminal"):
            first.result(timeout=5)

    assert orchestrator.jobs[job["payload"]["job_id"]]["dispatch"]["stage"] == "terminal"
    assert claim["action_id"] == action["payload"]["action_id"]


def test_expired_lease_fails_closed(tmp_path: Path) -> None:
    current = [datetime(2026, 8, 27, tzinfo=timezone.utc)]
    orchestrator = make_orchestrator(tmp_path, clock=lambda: current[0])
    job = job_envelope(lease_ttl_seconds=30)
    orchestrator.intake(job)
    current[0] += timedelta(seconds=31)
    terminals = orchestrator.reap_expired()
    assert len(terminals) == 1
    assert terminals[0]["payload"]["final_status"] == "failed"
    assert orchestrator.jobs[job["payload"]["job_id"]]["terminal_reason"] == "job_lease_expired"


def test_http_endpoints_use_orchestrator(tmp_path: Path) -> None:
    client = TestClient(create_app(make_orchestrator(tmp_path)))
    job = job_envelope()
    response = client.post("/v1/jobs", json=job)
    assert response.status_code == 200
    assert response.json()["messages"][0]["payload"]["verb"] == "create_sandbox"
    assert client.get("/health").json()["status"] == "ok"


def _connector_headers(monkeypatch) -> dict[str, str]:
    monkeypatch.setenv(
        "RAPHAEL_DISPATCH_TOKENS",
        json.dumps({"connector-a": {"tenant_id": "tenant-a", "role": "connector"}}),
    )
    return {"Authorization": "Bearer connector-a"}


def test_reaper_runs_automatically_without_manual_endpoint(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("RAPHAEL_LEASE_REAP_INTERVAL_SECONDS", "0.1")
    current = [datetime(2026, 9, 6, tzinfo=timezone.utc)]
    orchestrator = make_orchestrator(tmp_path, clock=lambda: current[0])
    action = orchestrator.intake(job_envelope(lease_ttl_seconds=30), tenant_id="tenant-a")["messages"][0]
    state = orchestrator.jobs[action["payload"]["job_id"]]

    with TestClient(create_app(orchestrator)):
        current[0] += timedelta(seconds=31)
        time.sleep(0.25)

    assert state["dispatch"]["stage"] == "terminal"
    assert state["terminal_reason"] == "job_lease_expired"


def test_startup_rehydrates_valid_pending_action_for_connector_poll(tmp_path: Path, monkeypatch) -> None:
    headers = _connector_headers(monkeypatch)
    original = make_orchestrator(tmp_path)
    job = job_envelope(lease_ttl_seconds=60)
    action = original.intake(job, tenant_id="tenant-a")["messages"][0]
    with TestClient(create_app(original)) as client:
        first_claim = client.get("/v1/tenants/tenant-a/jobs/next", headers=headers).json()["claim"]

    restarted = make_orchestrator(tmp_path)
    with TestClient(create_app(restarted)) as client:
        response = client.get("/v1/tenants/tenant-a/jobs/next", headers=headers)

    assert response.status_code == 200
    assert response.json()["messages"] == [action]
    assert response.json()["pending"] is True
    assert response.json()["claim"]["action_id"] == action["payload"]["action_id"]
    assert response.json()["claim"] == first_claim
    assert restarted.jobs[job["payload"]["job_id"]]["dispatch"]["pending_action"] == action


def test_startup_rehydrates_stale_job_as_lease_expired(tmp_path: Path) -> None:
    original = make_orchestrator(tmp_path)
    job = job_envelope(lease_ttl_seconds=30)
    original.intake(job, tenant_id="tenant-a")
    state = original.jobs[job["payload"]["job_id"]]
    state["dispatch"]["last_activity_at"] = "2000-01-01T00:00:00Z"
    original._save(state)

    restarted = make_orchestrator(tmp_path)
    with TestClient(create_app(restarted)):
        pass

    persisted = restarted.store.get_run(job["payload"]["job_id"])
    assert job["payload"]["job_id"] not in restarted.jobs
    assert persisted["dispatch"]["stage"] == "terminal"
    assert persisted["status"] == "failed_closed"
    assert persisted["terminal_reason"] == "job_lease_expired"


def test_producer_retry_after_restart_reuses_persisted_progress(tmp_path: Path) -> None:
    original = make_orchestrator(tmp_path)
    job = job_envelope(lease_ttl_seconds=60)
    create = original.intake(job, tenant_id="tenant-a")["messages"][0]
    expected = original.receive_result(
        result_for(create, result=create_result(job["payload"]["job_id"]))
    )["messages"][0]

    restarted = make_orchestrator(tmp_path)
    replay = restarted.intake(job, tenant_id="tenant-a")
    persisted = restarted.store.get_run(job["payload"]["job_id"])

    assert replay == {"messages": [expected], "idempotent_replay": True}
    assert persisted["sandbox_id"] == "sb-1"
    assert persisted["dispatch"]["pending_action"] == expected


def test_validation_plan_targets_observed_resource():
    state = {'failure_signature': {'key': 'before', 'normalized': {
        'resource_kind': 'Deployment', 'resource_name': 'worker-api'}}}
    plan = Orchestrator._validation_args(state)['plan']
    assert plan['health_checks'][0]['resource'] == 'deployment/worker-api'
    assert plan['compare_to_signature_key'] == 'before'


def test_validation_plan_refuses_missing_resource_identity():
    with pytest.raises(ValueError, match='Observed resource identity'):
        Orchestrator._validation_args({'failure_signature': {'key': 'before'}})


def test_expiry_during_result_persistence_cannot_revive_job(tmp_path: Path) -> None:
    current = [datetime.now(timezone.utc)]
    o = make_orchestrator(tmp_path, clock=lambda: current[0])
    action = o.intake(job_envelope(lease_ttl_seconds=30), tenant_id="tenant-a")["messages"][0]
    job_id = action["payload"]["job_id"]
    o.claim_action(o.jobs[job_id], "connector-a")
    reached, release = threading.Event(), threading.Event()
    save = o._save

    def slow_save(state):
        if state is not o.jobs[job_id]:
            reached.set()
            assert release.wait(5)
        save(state)

    o._save = slow_save
    with ThreadPoolExecutor(2) as pool:
        result = pool.submit(o.receive_result, result_for(action, result=create_result(job_id)), "connector-a")
        assert reached.wait(5)
        current[0] += timedelta(seconds=31)
        poll = pool.submit(o.claim_action, o.jobs[job_id], "connector-a")
        release.set()
        with pytest.raises(OrchestrationError, match="exceeded"):
            result.result(timeout=5)
        assert poll.result(timeout=5) is None
    assert o.jobs[job_id]["dispatch"]["stage"] == "terminal"
    assert o.store.get_run(job_id)["dispatch"]["stage"] == "terminal"


def test_uncertain_publication_is_not_repeated_after_restart(tmp_path: Path) -> None:
    o = make_orchestrator(tmp_path)
    action = o.intake(job_envelope())["messages"][0]
    job_id = action["payload"]["job_id"]
    state = o.jobs[job_id]
    action = o._issue_action(state, "finalize_result", {"require_patch": True})
    calls = []

    def uncertain_publish(state):
        calls.append(state["run_id"])
        raise RuntimeError("response lost after publication")

    o.hooks.publish = uncertain_publish
    result = result_for(action)
    with pytest.raises(RuntimeError, match="response lost"):
        o.receive_result(result)
    restarted = make_orchestrator(tmp_path)
    restarted.hooks.publish = uncertain_publish
    restarted.rehydrate()
    with pytest.raises(OrchestrationError, match="already started"):
        restarted.receive_result(result)
    assert calls == [job_id]
    assert restarted.jobs[job_id]["dispatch"]["stage"] == "terminal"


@pytest.mark.parametrize("restart", [False, True])
def test_terminal_result_replays_after_response_loss_and_restart(tmp_path: Path, monkeypatch, restart: bool) -> None:
    headers = _connector_headers(monkeypatch)
    original = make_orchestrator(tmp_path)
    job = job_envelope()
    job_id = job["payload"]["job_id"]
    original.intake(job, tenant_id="tenant-a")
    from raphael_dispatch.auth import principal_from_request
    owner = principal_from_request(headers["Authorization"], "connector").connector_id
    action = original.next_tenant_action("tenant-a", owner)["messages"][0]
    result = result_for(action, status="failed", error={"code": "synthetic", "message": "failed"})
    first = original.receive_result(result, owner)
    assert first["messages"][0]["kind"] == "terminal"
    current = make_orchestrator(tmp_path) if restart else original
    with TestClient(create_app(current)) as client:
        replay = client.post("/v1/results", headers=headers, json=result)
        assert replay.status_code == 200
        assert replay.json() == {"messages": first["messages"], "idempotent_replay": True}
        assert client.get("/v1/tenants/tenant-a/jobs/next", headers=headers).json()["messages"] == []
        changed = result_for(action, status="failed", error={"code": "different", "message": "changed"})
        assert client.post("/v1/results", headers=headers, json=changed).status_code == 422
        monkeypatch.setenv("RAPHAEL_DISPATCH_TOKENS", json.dumps({
            "other-owner": {"tenant_id": "tenant-a", "role": "connector"},
            "other-tenant": {"tenant_id": "tenant-b", "role": "connector"},
        }))
        assert client.post("/v1/results", headers={"Authorization": "Bearer other-owner"}, json=result).status_code == 422
        assert client.post("/v1/results", headers={"Authorization": "Bearer other-tenant"}, json=result).status_code == 403


def test_production_profile_fails_closed_on_a_mock_cluster_backend(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("RAPHAEL_AUTH_SOURCE", "db")
    orchestrator = make_orchestrator(tmp_path)
    job = job_envelope()
    action = orchestrator.intake(job)["messages"][0]
    created = create_result(job["payload"]["job_id"])
    created["cluster_backend"] = "mock"
    messages = orchestrator.receive_result(result_for(action, result=created))["messages"]
    assert messages[0]["kind"] == "terminal"
    assert messages[0]["payload"]["final_status"] == "failed"
    state = orchestrator.store.get_run(job["payload"]["job_id"])
    assert state["terminal_reason"] == "simulated_sandbox_refused"


def test_mock_cluster_backend_still_works_outside_production(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("RAPHAEL_AUTH_SOURCE", raising=False)
    orchestrator = make_orchestrator(tmp_path)
    job = job_envelope()
    action = orchestrator.intake(job)["messages"][0]
    created = create_result(job["payload"]["job_id"])
    created["cluster_backend"] = "mock"
    messages = orchestrator.receive_result(result_for(action, result=created))["messages"]
    assert messages[0]["payload"]["verb"] == "deploy_revision"


@pytest.mark.parametrize(("verb", "expected_status"), [("cancel", "cancelled"), ("escalate", "escalated")])
def test_cancel_or_escalate_before_claim_stops_job_without_overwriting_status(
    tmp_path: Path, verb: str, expected_status: str
) -> None:
    from raphael_agent.runs import apply_run_action

    orchestrator = make_orchestrator(tmp_path)
    job = job_envelope()
    job_id = job["payload"]["job_id"]
    orchestrator.intake(job, tenant_id="tenant-a")

    apply_run_action(
        job_id,
        {"action_id": f"act-{verb}", "verb": verb, "notes": "operator stopped run"},
        store=orchestrator.store,
    )
    assert orchestrator.store.get_run(job_id)["status"] == expected_status

    next_msg = orchestrator.next_tenant_action("tenant-a", "conn-1")
    assert next_msg == {"messages": [], "pending": False}

    persisted = orchestrator.store.get_run(job_id)
    assert persisted["status"] == expected_status
    assert persisted["dispatch"]["stage"] == "terminal"
    assert persisted["dispatch"]["terminal_message"]["payload"]["final_status"] == expected_status


def test_cancel_during_active_sandbox_triggers_destroy_sandbox_then_terminal(tmp_path: Path) -> None:
    from raphael_agent.runs import apply_run_action

    orchestrator = make_orchestrator(tmp_path)
    job = job_envelope()
    job_id = job["payload"]["job_id"]
    orchestrator.intake(job, tenant_id="tenant-a")

    first = orchestrator.next_tenant_action("tenant-a", "conn-1")["messages"][0]
    orchestrator.receive_result(result_for(first, result=create_result(job_id)), connector_id="conn-1")
    assert orchestrator.store.get_run(job_id)["sandbox_id"] == "sb-1"

    apply_run_action(job_id, {"action_id": "act-cancel-live", "verb": "cancel"}, store=orchestrator.store)

    cleanup = orchestrator.next_tenant_action("tenant-a", "conn-1")
    assert cleanup["pending"] is True
    destroy_action = cleanup["messages"][0]
    assert destroy_action["payload"]["verb"] == "destroy_sandbox"
    assert destroy_action["payload"]["args"] == {"reason": "cancelled"}
    assert orchestrator.store.get_run(job_id)["status"] == "cancelled"

    end = orchestrator.receive_result(
        result_for(
            destroy_action,
            result={"sandbox_id": "sb-1", "status": "destroyed", "destroyed_at": "2027-01-02T10:00:00Z"},
        ),
        connector_id="conn-1",
    )["messages"]
    assert len(end) == 1
    assert end[0]["kind"] == "terminal"
    assert end[0]["payload"]["final_status"] == "cancelled"
    assert end[0]["payload"]["instructions"] == "discard_local_copy"
    assert orchestrator.store.get_run(job_id)["status"] == "cancelled"
    assert orchestrator.next_tenant_action("tenant-a", "conn-1") == {"messages": [], "pending": False}

