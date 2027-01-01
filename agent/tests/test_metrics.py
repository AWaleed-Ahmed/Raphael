"""Operator metrics summary tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from starlette.testclient import TestClient

from raphael_agent.http_api.app import create_app
from raphael_agent.metrics import summarize_store
from raphael_agent.runs import apply_run_action, create_run
from raphael_agent.store import RunStore


def test_summarize_store(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("RAPHAEL_AGENT_DATA_DIR", str(tmp_path))
    store = RunStore(tmp_path)
    store.save_run(
        {
            "run_id": "m1",
            "status": "success_draft_pr_ready",
            "created_at": "2026-08-10T12:00:00Z",
            "updated_at": "2026-08-10T12:01:00Z",
            "attempt_count": {"diagnosis": 1, "patch": 1},
            "publish": {"mode": "dry_run", "dry_run": True, "ok": True},
        }
    )
    store.save_run(
        {
            "run_id": "m2",
            "status": "escalated",
            "created_at": "2026-08-10T12:00:00Z",
            "updated_at": "2026-08-10T12:00:30Z",
            "attempt_count": {"diagnosis": 1, "patch": 0},
        }
    )
    store.append_decision(
        {
            "decision": "accepted",
            "event_id": "e1",
            "fingerprint": "f",
            "decided_at": "2026-08-10T12:00:00Z",
        }
    )
    summary = summarize_store(store)
    assert summary["runs_total"] == 2
    assert summary["by_terminal_status"]["success_draft_pr_ready"] == 1
    assert summary["by_terminal_status"]["escalated"] == 1
    assert summary["publish_modes"]["dry_run"] == 1
    assert summary["ingest_decisions"]["accepted"] == 1
    assert summary["patch_attempts_total"] == 1
    # Neither legacy record has a reliable finish time.
    assert summary["avg_run_duration_seconds"] is None


def test_duration_ignores_active_runs_and_later_actions(monkeypatch):
    store = RunStore()
    start = "2026-08-10T12:00:00Z"
    end = "2026-08-10T12:01:00Z"
    store.save_run({
        "run_id": "original",
        "status": "success_draft_pr_ready",
        "created_at": start,
        "updated_at": end,
        "audit_events": [
            {"node": "publish_or_escalate", "event": "success_draft_pr_ready", "at": end},
        ],
    })
    assert summarize_store(store)["avg_run_duration_seconds"] == 60

    monkeypatch.setattr("raphael_agent.runs.utc_now", lambda: "2026-09-09T12:01:00Z")
    for action in [
        {"verb": "feedback", "action_id": "rate", "outcome": "accepted"},
        {"verb": "escalate", "action_id": "note", "notes": "Follow up"},
    ]:
        apply_run_action("original", action, store=store)
        assert summarize_store(store)["avg_run_duration_seconds"] == 60

    store.save_run({
        "run_id": "retry",
        "parent_run_id": "original",
        "status": "running",
        "created_at": end,
        "updated_at": "2026-08-10T12:10:00Z",
    })
    assert summarize_store(store)["avg_run_duration_seconds"] == 60


def test_failed_closed_duration_uses_last_graph_event(monkeypatch):
    monkeypatch.setenv("RAPHAEL_MANUAL_RUN_GRAPH", "1")
    monkeypatch.setenv("RAPHAEL_DISPATCH_BRIDGE_ENABLED", "0")
    monkeypatch.delenv("RAPHAEL_AGENT_SANDBOX_MODE", raising=False)
    store = RunStore()
    created = create_run({
        "trigger_kind": "manual_ui",
        "action_id": "manual-default",
        "repository": {"owner": "raphael", "name": "demo"},
        "commit_sha": "abcdef1234567",
    }, store=store)
    run = store.get_run(created["run_id"])
    assert run["status"] == "failed_closed"
    assert run["terminal_reason"] == "sandbox_mode_unsupported"
    assert summarize_store(store)["avg_run_duration_seconds"] is not None

    run["created_at"] = "2026-08-10T12:00:00Z"
    run["audit_events"][-1]["at"] = "2026-08-10T12:00:30Z"
    run["audit_events"].extend([
        {"node": "interface", "event": "feedback", "at": "2026-08-11T12:00:00Z"},
        {"node": "github_command", "event": "escalate", "at": "2026-08-12T12:00:00Z"},
    ])
    store.save_run(run)
    assert summarize_store(store)["avg_run_duration_seconds"] == 30


@pytest.mark.parametrize("status, evidence", [
    ("cancelled", {"audit_events": [{"event": "cancel", "at": "2026-08-10T12:00:30Z"}]}),
    ("escalated", {"terminal_reason": "human_requested", "audit_events": [
        {"event": "escalate", "at": "2026-08-10T12:00:30Z"},
        {"event": "escalate", "at": "2026-08-12T12:00:00Z"},
    ]}),
    ("escalated", {"escalation_report": {"escalated_at": "2026-08-10T12:00:30Z"}}),
    ("failed_closed", {"audit_events": [
        {"node": "localize", "event": "error", "at": "2026-08-10T12:00:05Z"},
        {"node": "publish_or_escalate", "event": "fail_closed", "at": "2026-08-10T12:00:30Z"},
    ]}),
    ("failed_closed", {"audit_events": [
        {"node": "validate", "event": "error", "at": "2026-08-10T12:00:30Z"},
    ]}),
    ("success_draft_pr_ready", {"dispatch": {"terminal_message": {"sent_at": "2026-08-10T12:00:30Z"}}}),
])
def test_duration_uses_terminal_transition(status, evidence):
    store = RunStore()
    store.save_run({
        "run_id": "finished",
        "status": status,
        "created_at": "2026-08-10T12:00:00Z",
        "updated_at": "2026-08-12T12:00:00Z",
        **evidence,
    })
    assert summarize_store(store)["avg_run_duration_seconds"] == 30


def test_metrics_endpoint(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("RAPHAEL_AGENT_DATA_DIR", str(tmp_path))
    client = TestClient(create_app())
    response = client.get("/v1/metrics")
    assert response.status_code == 200
    body = response.json()
    assert "runs_total" in body
    assert "by_terminal_status" in body
