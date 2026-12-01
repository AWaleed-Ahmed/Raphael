"""Vercel mode, phase 4: the remaining writers use Supabase and never touch the disk.

Skipped unless RAPHAEL_TEST_DATABASE_URL is set.
"""

from __future__ import annotations

import json
import os
import stat
import threading
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from tests.supabase_testdb import query, requires_test_db, use_test_database

pytestmark = requires_test_db
AGENT_ROOT = Path(__file__).resolve().parents[1]
GH_WORKFLOW = AGENT_ROOT / "fixtures" / "github_workflow_run_failure.json"
WORKSPACE = AGENT_ROOT.parent / "sandbox" / "harness" / "scenarios" / "probe_port_mismatch"


@pytest.fixture
def vercel_mode(monkeypatch, tmp_path):
    """Supabase stores, and a data directory nothing is allowed to create or write."""
    use_test_database(monkeypatch)
    monkeypatch.setenv("RAPHAEL_AGENT_STORE", "supabase")
    monkeypatch.setenv("RAPHAEL_IDENTITY_STORE", "supabase")
    monkeypatch.delenv("RAPHAEL_LEARNING_SNAPSHOT", raising=False)
    locked = tmp_path / "read-only"
    locked.mkdir()
    locked.chmod(stat.S_IRUSR | stat.S_IXUSR)
    monkeypatch.setenv("RAPHAEL_AGENT_DATA_DIR", str(locked / "data"))
    monkeypatch.chdir(locked)
    yield locked
    locked.chmod(stat.S_IRWXU)
    assert list(locked.iterdir()) == [], "Vercel mode wrote under the data directory"


def supabase_store():
    from raphael_agent.store import open_run_store

    return open_run_store()


def test_feedback_round_trip(vercel_mode):
    from raphael_agent.feedback import SupabaseFeedbackRecorder, default_feedback_recorder

    recorder = default_feedback_recorder()
    assert isinstance(recorder, SupabaseFeedbackRecorder)
    row = recorder.record({"run_id": "run-1", "outcome": "accepted", "source": "manual", "actor": "octo"})
    assert [event["event_id"] for event in recorder.read_all()] == [row["event_id"]]
    assert query("SELECT count(*) FROM raphael_core.events WHERE stream = 'feedback'")[0][0] == 1


def test_telemetry_goes_to_the_events_stream(vercel_mode):
    from raphael_agent.telemetry import record_run_outcome

    record_run_outcome({"run_id": "run-1", "status": "escalated", "terminal_reason": "budget_exhausted",
                        "repository": {"owner": "o", "name": "r"}})
    assert query("SELECT count(*) FROM raphael_core.events WHERE stream = 'telemetry'")[0][0] == 1


def test_learning_snapshot_round_trip(vercel_mode):
    from raphael_agent.learning import build_learning_snapshot, load_learning_snapshot, save_learning_snapshot

    snapshot = build_learning_snapshot(feedback_rows=[], runs=[])
    assert str(save_learning_snapshot(snapshot)).startswith("supabase:")
    assert load_learning_snapshot() == snapshot


def test_check_run_and_terminal_comment_sidecars_follow_the_run_store(vercel_mode):
    from raphael_agent.github_commands import auto_comments, check_runs

    store = supabase_store()
    assert store.root is None
    check_runs._save_row(store, "run-1", {"check_run_id": 7, "status": "in_progress"})
    assert check_runs._row(store, "run-1") == {"check_run_id": 7, "status": "in_progress"}
    assert check_runs._row(store, "absent") is None
    assert not auto_comments._already_emitted(store, "run-1", "escalated")
    auto_comments._mark_emitted(store, "run-1", "escalated", posted=True)
    assert auto_comments._already_emitted(store, "run-1", "escalated")
    assert not auto_comments._already_emitted(store, "run-1", "success_draft_pr_ready")


def test_command_idempotency_round_trip(vercel_mode):
    from raphael_agent.github_commands.idempotency import SupabaseCommandIdempotencyStore, open_command_idempotency

    store = open_command_idempotency(supabase_store())
    assert isinstance(store, SupabaseCommandIdempotencyStore)
    store.put({"decision": "replied"}, comment_id="11", delivery_id="d-1")
    assert open_command_idempotency(supabase_store()).get(comment_id=None, delivery_id="d-1") == {"decision": "replied"}
    assert store.get(comment_id="12", delivery_id=None) is None


def test_rate_limit_is_atomic_across_instances(vercel_mode):
    from raphael_agent.github_commands.rate_limit import SupabaseCommandRateLimiter, open_command_rate_limiter

    limiter = open_command_rate_limiter(supabase_store(), limit=3)
    assert isinstance(limiter, SupabaseCommandRateLimiter)
    # Twelve instances race for one bucket of three.
    barrier = threading.Barrier(12)
    results: list[bool] = []
    lock = threading.Lock()

    def attempt() -> None:
        mine = open_command_rate_limiter(supabase_store(), limit=3)
        barrier.wait()
        allowed, _ = mine.allow("o", "r", "octo")
        with lock:
            results.append(allowed)

    threads = [threading.Thread(target=attempt) for _ in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert sorted(results) == [False] * 9 + [True] * 3
    assert limiter.allow("o", "r", "someone-else") == (True, 2)


def test_healthy_catalog_round_trip_across_instances(vercel_mode):
    from raphael_agent.localization.catalog import HealthyCatalogStore

    ids = dict(company_id="c1", client_id="cl1", tenant_id="t1", service_name="api", environment="prod")
    HealthyCatalogStore().record_healthy_release(client_name="Client", git_sha="abc1234", **ids,
                                                 golden_trace_spans={"GET /": ["a", "b"]})
    other = HealthyCatalogStore()
    assert other.get_last_known_good_sha(**ids) == "abc1234"
    assert other.get_golden_trace(**ids, operation="GET /") == ["a", "b"]
    assert other.get_catalog_entry(**{**ids, "environment": "staging"}) is None


def test_webhook_and_run_actions_write_nothing_to_disk(vercel_mode, monkeypatch):
    from raphael_agent.http_api import create_app

    monkeypatch.delenv("RAPHAEL_GITHUB_WEBHOOK_SECRET", raising=False)
    monkeypatch.delenv("RAPHAEL_INGEST_RUN_GRAPH", raising=False)
    monkeypatch.delenv("RAPHAEL_INTERFACE_TOKEN", raising=False)
    monkeypatch.setenv("RAPHAEL_INGEST_COOLDOWN_SECONDS", "0")
    monkeypatch.setenv("RAPHAEL_INGEST_MAX_CONCURRENT_RUNS", "10")
    monkeypatch.setenv("RAPHAEL_PARTNER_MODE", "dry_run")
    monkeypatch.setenv("RAPHAEL_PUBLISH_MODE", "dry_run")
    monkeypatch.setenv("RAPHAEL_LLM_DIAGNOSIS", "0")
    monkeypatch.setenv("RAPHAEL_MANUAL_RUN_GRAPH", "0")
    client = TestClient(create_app())

    webhook = client.post("/v1/webhooks/github", content=GH_WORKFLOW.read_bytes(), headers={
        "Content-Type": "application/json", "X-GitHub-Event": "workflow_run", "X-GitHub-Delivery": "deliv-vercel-1"})
    assert webhook.status_code == 202, webhook.text
    assert webhook.json()["ingest"]["decision"] == "accepted"

    body = {"trigger_kind": "manual_ui", "action_id": "act-vercel-1", "repository": {"owner": "raphael", "name": "demo"},
            "commit_sha": "abcdef1234567", "workspace_path": str(WORKSPACE),
            "manifests": {"type": "yaml", "path": "deploy/manifests"}, "sandbox_mode": "skipped"}
    created = client.post("/v1/runs", json=body)
    assert created.status_code == 201, created.text
    replay = client.post("/v1/runs", json=body)
    assert replay.status_code == 200 and replay.json()["idempotent_replay"] is True
    run_id = created.json()["run_id"]
    feedback = client.post(f"/v1/runs/{run_id}/actions",
                           json={"verb": "feedback", "action_id": "act-vercel-fb", "outcome": "rejected", "notes": "no"})
    assert feedback.status_code == 200, feedback.text
    escalated = client.post(f"/v1/runs/{run_id}/actions", json={"verb": "escalate", "action_id": "act-vercel-esc"})
    assert escalated.status_code == 200 and escalated.json()["status"] == "escalated"

    streams = dict(query("SELECT stream, count(*) FROM raphael_core.events GROUP BY stream"))
    assert streams.get("interface_actions", 0) >= 3 and streams.get("feedback", 0) >= 1
    assert query("SELECT count(*) FROM raphael_core.runs")[0][0] >= 2
    assert query("SELECT count(*) FROM raphael_core.raw_events")[0][0] >= 1
    payloads = [json.dumps(row[0]) for row in query("SELECT payload FROM raphael_core.events")]
    assert not any(str(vercel_mode) in payload for payload in payloads)
    assert os.access(vercel_mode, os.W_OK) is False
