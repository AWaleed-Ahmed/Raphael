"""Vercel mode, phase 3: dispatch behaves the same across serverless instances.

Each test builds independent app instances (separate Orchestrator objects, as on
separate Vercel instances) that share only the Supabase test database.
Skipped unless RAPHAEL_TEST_DATABASE_URL is set.
"""

import json
import os
import threading
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from starlette.testclient import TestClient

from raphael_dispatch.app import create_app
from raphael_dispatch.orchestrator import Orchestrator
from raphael_dispatch.shared_state import SharedStateLock

DB_URL = os.environ.get("RAPHAEL_TEST_DATABASE_URL", "").strip()
pytestmark = pytest.mark.skipif(not DB_URL, reason="RAPHAEL_TEST_DATABASE_URL is not set")
TOKENS = {"producer-a": {"tenant_id": "a", "role": "producer"},
          **{f"connector-{n}": {"tenant_id": "a", "role": "connector"} for n in range(1, 9)}}


def job() -> dict:
    job_id = str(uuid4())
    return {"protocol_version": "1.0", "message_id": str(uuid4()), "job_id": job_id,
            "kind": "job", "sent_at": "2026-11-29T00:00:00Z", "payload": {
                "job_id": job_id, "repository": {"clone_url": "https://example.com/a.git"},
                "commit_sha": "0123456789abcdef0123456789abcdef01234567",
                "narrowed_location": {"file_path": "deploy/app.yaml"}, "lease_ttl_seconds": 30}}


@pytest.fixture
def instances(monkeypatch):
    import psycopg

    monkeypatch.setenv("RAPHAEL_DATABASE_URL", DB_URL)
    monkeypatch.setenv("RAPHAEL_AGENT_STORE", "supabase")
    monkeypatch.setenv("RAPHAEL_DISPATCH_STATE", "supabase")
    monkeypatch.setenv("RAPHAEL_DISPATCH_TOKENS", json.dumps(TOKENS))
    monkeypatch.delenv("RAPHAEL_ALLOW_INSECURE_LOCAL", raising=False)
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        conn.execute("TRUNCATE raphael_core.runs, raphael_core.decisions, raphael_core.raw_events RESTART IDENTITY")

    def make() -> TestClient:
        return TestClient(create_app(Orchestrator()))

    return make


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def poll(client: TestClient, token: str) -> dict:
    response = client.get("/v1/tenants/a/jobs/next", headers=auth(token))
    assert response.status_code == 200, response.text
    return response.json()


def submit(client: TestClient) -> str:
    response = client.post("/v1/tenants/a/jobs", headers=auth("producer-a"), json=job())
    assert response.status_code == 202, response.text
    return response.json()["job_id"]


def failed_result(job_id: str, action: dict) -> dict:
    return {"protocol_version": "1.0", "message_id": str(uuid4()), "job_id": job_id, "kind": "result",
            "sent_at": datetime.now(timezone.utc).isoformat(),
            "payload": {"job_id": job_id, "action_id": action["action_id"], "verb": action["verb"],
                        "status": "failed", "error": {"code": "forged", "message": "not the claimant"}}}


def test_shared_mode_uses_the_postgres_lock_and_default_keeps_the_rlock(instances, monkeypatch):
    assert isinstance(Orchestrator()._state_lock, SharedStateLock)
    monkeypatch.delenv("RAPHAEL_DISPATCH_STATE")
    assert not isinstance(Orchestrator()._state_lock, SharedStateLock)


def test_job_submitted_on_one_instance_is_claimed_on_another(instances):
    a, b = instances(), instances()
    submit(a)
    claimed = poll(b, "connector-1")
    assert claimed["pending"] is True and claimed["messages"]
    # The claimant replays its own claim from either instance; nobody else sees it.
    assert poll(a, "connector-1")["claim"] == claimed["claim"]
    assert poll(a, "connector-2") == {"messages": [], "pending": False}


def test_wrong_owner_result_is_rejected_on_another_instance(instances):
    a, b = instances(), instances()
    job_id = submit(a)
    claimed = poll(a, "connector-1")
    action = claimed["messages"][0]["payload"]
    assert b.post("/v1/results", headers=auth("connector-2"), json=failed_result(job_id, action)).status_code == 422
    assert poll(b, "connector-1")["messages"][0]["payload"]["action_id"] == action["action_id"]


def test_expired_claim_is_reaped_by_another_instance_before_a_late_result(instances):
    a, b = instances(), instances()
    job_id = submit(a)
    claimed = poll(a, "connector-1")
    action = claimed["messages"][0]["payload"]
    later = datetime.now(timezone.utc) + timedelta(seconds=31)
    b.app.state.orchestrator.clock = lambda: later
    poll(b, "connector-2")  # any transaction on B reaps the lapsed lease
    stored = b.app.state.orchestrator.store.get_run(job_id)
    assert stored["status"] == "failed_closed" and stored["terminal_reason"] == "job_lease_expired"
    assert a.post("/v1/results", headers=auth("connector-1"), json=failed_result(job_id, action)).status_code == 422


def test_concurrent_polls_on_separate_instances_claim_exactly_once(instances):
    seed = instances()
    submit(seed)
    clients = [instances() for _ in range(6)]
    barrier = threading.Barrier(len(clients))
    results: list[dict] = []
    lock = threading.Lock()

    def race(index: int) -> None:
        barrier.wait()
        body = poll(clients[index], f"connector-{index + 1}")
        with lock:
            results.append(body)

    threads = [threading.Thread(target=race, args=(n,)) for n in range(len(clients))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert len(results) == len(clients)
    winners = [body for body in results if body["messages"]]
    assert len(winners) == 1, results
    assert all(body == {"messages": [], "pending": False} for body in results if not body["messages"])
