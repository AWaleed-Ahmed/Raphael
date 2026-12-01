"""Vercel mode, phase 5 end to end: two independent app instances on one database.

webhook on A → bridge submits the job → connector claims on B → result on A →
next action from B, with RAPHAEL_RUNTIME=vercel and a read-only data directory.
Skipped unless RAPHAEL_TEST_DATABASE_URL is set.
"""

from __future__ import annotations

import hashlib
import hmac
import importlib.util
import json
import os
import stat
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from tests.test_orchestrator import create_result, result_for

DB_URL = os.environ.get("RAPHAEL_TEST_DATABASE_URL", "").strip()
pytestmark = pytest.mark.skipif(not DB_URL, reason="RAPHAEL_TEST_DATABASE_URL is not set")
ROOT = Path(__file__).resolve().parents[2]
WEBHOOK = ROOT / "agent" / "fixtures" / "github_workflow_run_failure.json"
TABLES = ("runs", "decisions", "raw_events", "events", "kv", "final_patches",
          "connectors", "session_access", "sessions", "oauth_states", "users", "tenant_repos", "tenants")
TENANT = "tenant-phase5"
INSTALLATION_ID = 424242
WEBHOOK_SECRET = "phase5-webhook-secret-value"


@pytest.fixture
def instances(monkeypatch, tmp_path):
    import psycopg

    locked = tmp_path / "read-only"
    locked.mkdir()
    locked.chmod(stat.S_IRUSR | stat.S_IXUSR)
    for key, value in {
        "RAPHAEL_DATABASE_URL": DB_URL, "RAPHAEL_RUNTIME": "vercel",
        "RAPHAEL_AGENT_STORE": "supabase", "RAPHAEL_IDENTITY_STORE": "supabase", "RAPHAEL_DISPATCH_STATE": "supabase",
        "RAPHAEL_DISPATCH_BRIDGE_ENABLED": "1", "RAPHAEL_INGEST_COOLDOWN_SECONDS": "0",
        "RAPHAEL_INGEST_MAX_CONCURRENT_RUNS": "10", "RAPHAEL_AGENT_DATA_DIR": str(locked / "data"),
        "CRON_SECRET": "phase5-cron-secret-value", "RAPHAEL_GITHUB_WEBHOOK_SECRET": WEBHOOK_SECRET, "RAPHAEL_PARTNER_MODE": "dry_run", "RAPHAEL_PUBLISH_MODE": "dry_run",
    }.items():
        monkeypatch.setenv(key, value)
    # Signed webhooks, as in production; never the insecure-local shortcut.
    monkeypatch.delenv("RAPHAEL_ALLOW_INSECURE_LOCAL", raising=False)
    monkeypatch.delenv("RAPHAEL_INGEST_RUN_GRAPH", raising=False)
    monkeypatch.chdir(locked)
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        conn.execute("TRUNCATE " + ", ".join(f"raphael_core.{t}" for t in TABLES) + " RESTART IDENTITY CASCADE")
    monkeypatch.delenv("RAPHAEL_DISPATCH_TOKENS", raising=False)
    # Onboard like production: an installed tenant with its repo, and a connector token.
    from raphael_agent.identity import open_identity_store

    identity = open_identity_store()
    identity.upsert_tenant(TENANT, installation_id=INSTALLATION_ID, github_account_id=9001,
                           github_login="raphael", account_type="Organization")
    identity.set_tenant_repos(TENANT, ["raphael/demo"])
    _, token = identity.create_connector(TENANT, label="phase 5 e2e")

    spec = importlib.util.spec_from_file_location("raphael_vercel_entry_e2e", ROOT / "api" / "index.py")
    entry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entry)  # module import builds one app; the two below are independent
    b = TestClient(entry.create_vercel_app())
    a = TestClient(entry.create_vercel_app())  # built last, so the ingest bridge submits through A
    yield a, b, {"Authorization": f"Bearer {token}"}
    locked.chmod(stat.S_IRWXU)
    assert list(locked.iterdir()) == [], "Vercel mode wrote under the data directory"


def test_webhook_claim_result_and_next_action_across_two_instances(instances):
    a, b, connector = instances
    assert a.app.state.orchestrator is not b.app.state.orchestrator

    payload = json.loads(WEBHOOK.read_bytes())
    payload["installation"] = {"id": INSTALLATION_ID}
    body = json.dumps(payload).encode()
    signature = "sha256=" + hmac.new(WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
    webhook = a.post("/v1/webhooks/github", content=body, headers={
        "Content-Type": "application/json", "X-GitHub-Event": "workflow_run", "X-GitHub-Delivery": "phase5-delivery-1",
        "X-Hub-Signature-256": signature})
    assert webhook.status_code == 202, webhook.text
    job_id = webhook.json()["dispatch_job_id"]
    assert job_id

    claimed = b.get(f"/v1/tenants/{TENANT}/jobs/next", headers=connector)
    assert claimed.status_code == 200, claimed.text
    action = claimed.json()["messages"][0]
    assert action["payload"]["job_id"] == job_id and action["payload"]["verb"] == "create_sandbox"

    result = a.post("/v1/results", headers=connector, json=result_for(action, result=create_result(job_id)))
    assert result.status_code == 200, result.text
    assert result.json()["messages"][0]["payload"]["verb"] == "deploy_revision"

    # B sees the advanced state: the connector's claimed replay is the new action.
    following = b.get(f"/v1/tenants/{TENANT}/jobs/next", headers=connector).json()
    assert following["messages"][0]["payload"]["verb"] == "deploy_revision"
    assert following["messages"][0]["payload"]["action_id"] == result.json()["messages"][0]["payload"]["action_id"]


def test_keepalive_pings_the_real_database_with_the_cron_secret(instances):
    a, b, _ = instances
    assert b.get("/v1/internal/keepalive").status_code == 401
    ok = b.get("/v1/internal/keepalive", headers={"Authorization": "Bearer phase5-cron-secret-value"})
    assert ok.status_code == 200 and ok.json() == {"ok": True}
