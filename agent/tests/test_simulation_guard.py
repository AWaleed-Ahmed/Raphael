"""Production profile (RAPHAEL_AUTH_SOURCE=db) refuses simulated sandboxes; dev and tests keep them."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from raphael_agent.graph import initial_run_state
from raphael_agent.graph.nodes import node_reproduce, node_validate
from raphael_agent.ingest import normalize_failed_run_event
from raphael_agent.production import production_problems
from raphael_agent.simulation_guard import ERROR_CODE, simulation_refusal

ROOT = Path(__file__).resolve().parents[1]


def _state(mode: str) -> dict:
    event = json.loads((ROOT / "fixtures" / "failed_run_event.json").read_text(encoding="utf-8"))
    workspace = ROOT / "fixtures" / "scenarios" / "probe_port_mismatch"
    event["workspace_path"] = str(workspace)
    seed = normalize_failed_run_event(event)
    seed["workspace_path"] = str(workspace)
    seed["manifests"] = event.get("manifests")
    return initial_run_state(seed, sandbox_mode=mode)


def test_guard_is_off_outside_the_production_profile(monkeypatch):
    monkeypatch.delenv("RAPHAEL_AUTH_SOURCE", raising=False)
    assert simulation_refusal(mode="recorded_stub", backend="mock") is None


def test_guard_refuses_recorded_stub_and_mock_backend_in_production(monkeypatch):
    monkeypatch.setenv("RAPHAEL_AUTH_SOURCE", "db")
    assert "recorded_stub" in simulation_refusal(mode="recorded_stub")
    assert "mock" in simulation_refusal(backend="mock")
    assert simulation_refusal(mode="live", backend="kind") is None
    assert simulation_refusal(mode="skipped") is None


@pytest.mark.parametrize("node", [node_reproduce, node_validate])
def test_production_run_fails_closed_instead_of_replaying_the_recording(monkeypatch, node):
    monkeypatch.setenv("RAPHAEL_AUTH_SOURCE", "db")
    monkeypatch.setenv("RAPHAEL_LLM_DIAGNOSIS", "0")
    updates = node(_state("recorded_stub"))
    assert updates["status"] == "failed_closed"
    assert updates["terminal_reason"] == ERROR_CODE
    assert updates["errors"][-1]["code"] == ERROR_CODE
    assert "sandbox_id" not in updates and "validation_results" not in updates
    assert updates["escalation_report"]["reason_code"] == "policy_blocked"


def test_recorded_stub_still_runs_for_local_dev_and_tests(monkeypatch):
    monkeypatch.delenv("RAPHAEL_AUTH_SOURCE", raising=False)
    monkeypatch.setenv("RAPHAEL_LLM_DIAGNOSIS", "0")
    updates = node_reproduce(_state("recorded_stub"))
    assert updates.get("status") != "failed_closed"
    assert updates["sandbox_id"]


def test_production_startup_rejects_demo_defaults(monkeypatch):
    monkeypatch.setenv("RAPHAEL_AUTH_SOURCE", "db")
    monkeypatch.delenv("RAPHAEL_ALLOW_INSECURE_LOCAL", raising=False)
    monkeypatch.setenv("RAPHAEL_GITHUB_WEBHOOK_SECRET", "x")
    monkeypatch.setenv("RAPHAEL_WEBHOOK_TOKEN_SECRET", "0123456789abcdef0123")
    for name in ("RAPHAEL_IDENTITY_STORE", "RAPHAEL_AGENT_STORE", "RAPHAEL_DISPATCH_STATE"):
        monkeypatch.delenv(name, raising=False)
    assert production_problems() == []
    for name, value in [("RAPHAEL_CLIENT_ID", "demo-client"), ("RAPHAEL_DEFAULT_REPO_OWNER", "raphael"),
                        ("RAPHAEL_AGENT_SANDBOX_MODE", "recorded_stub"), ("RAPHAEL_CLUSTER_BACKEND", "mock")]:
        monkeypatch.setenv(name, value)
        assert any(name in problem for problem in production_problems()), name
        monkeypatch.delenv(name)
