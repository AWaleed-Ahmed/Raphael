"""Tenant data deletion and retention on the local (file and SQLite) stores."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from starlette.testclient import TestClient

from raphael_agent.feedback import default_feedback_recorder
from raphael_agent.http_api.app import create_app
from raphael_agent.identity import IdentityStore
from raphael_agent.ingest.installations import handle_installation_event
from raphael_agent.store import open_run_store
from raphael_agent.tenant_data import delete_tenant_data, purge_expired, retention_days


def run_doc(run_id: str, tenant: str, owner: str, name: str, *, updated: str | None = None) -> dict:
    stamp = updated or datetime.now(timezone.utc).isoformat()
    return {
        "run_id": run_id,
        "tenant_id": tenant,
        "repository": {"owner": owner, "name": name},
        "commit_sha": "a" * 40,
        "status": "running",
        "created_at": stamp,
        "updated_at": stamp,
        "trigger": {"kind": "manual_ui", "event_id": f"ev-{run_id}"},
    }


@pytest.fixture(params=["json", "sqlite"])
def world(request, tmp_path, monkeypatch):
    monkeypatch.setenv("RAPHAEL_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("RAPHAEL_AGENT_STORE", request.param)
    monkeypatch.setenv("RAPHAEL_AUTH_SOURCE", "db")
    monkeypatch.delenv("RAPHAEL_ALLOW_INSECURE_LOCAL", raising=False)
    monkeypatch.delenv("RAPHAEL_FEEDBACK_RECORDER", raising=False)
    identity = IdentityStore()
    for tenant, account, login, repo in (("gh-100", 100, "acme", "acme/api"), ("gh-200", 200, "solo", "solo/app")):
        identity.upsert_tenant(tenant, installation_id=account, github_account_id=account, github_login=login, account_type="Organization")
        identity.set_tenant_repos(tenant, [repo])
    store = open_run_store()
    for tenant, owner, name in (("gh-100", "acme", "api"), ("gh-200", "solo", "app")):
        for index in range(2):
            run_id = f"run-{owner}-{index}"
            run = run_doc(run_id, tenant, owner, name)
            run["trigger"]["raw_ref"] = store.save_raw_event(f"ev-{run_id}", {"owner": owner})
            store.save_run(run)
            store.append_decision(
                {"decision": "accepted", "event_id": f"ev-{run_id}", "run_id": run_id,
                 "repository": {"owner": owner, "name": name}, "decided_at": run["updated_at"]}
            )
        default_feedback_recorder().record({"run_id": f"run-{owner}-0", "outcome": "accepted", "source": "manual"})
    return {"store": store, "identity": identity, "tmp": tmp_path}


def snapshot(world, tenant_prefix: str) -> dict:
    """Everything that still names the tenant, across runs, evidence, feedback, identity."""
    store, tmp = world["store"], world["tmp"]
    left = {
        "runs": [run["run_id"] for run in store.iter_runs() if tenant_prefix in run["run_id"]],
        "raw": [p.name for p in (tmp / "raw_events").glob("*") if tenant_prefix in p.name],
        "run_docs": [p.name for p in (tmp / "runs").glob("*") if tenant_prefix in p.name],
    }
    decisions = tmp / "ingest_decisions.jsonl"
    left["decisions"] = (
        [line for line in decisions.read_text().splitlines() if f"run-{tenant_prefix}" in line] if decisions.is_file() else []
    )
    feedback = tmp / "feedback.jsonl"
    left["feedback"] = (
        [line for line in feedback.read_text().splitlines() if f"run-{tenant_prefix}" in line] if feedback.is_file() else []
    )
    return left


def test_deletion_leaves_nothing_for_the_tenant_and_keeps_the_others(world):
    identity = world["identity"]
    identity.create_connector("gh-100", label="ci")
    session = identity.create_session(1, "octo", {"gh-100": "operator"})
    shared = identity.create_session(2, "both", {"gh-100": "operator", "gh-200": "reader"})
    assert any(snapshot(world, "acme").values())

    counts = delete_tenant_data("gh-100", store=world["store"], identity=identity)

    assert counts["runs"] >= 2 and counts["identity_connectors"] == 1
    assert not any(snapshot(world, "acme").values()), snapshot(world, "acme")
    assert identity.list_connectors("gh-100") == []
    assert identity.tenant_repositories("gh-100") == []
    assert identity.session_principal(session, None) is None
    assert identity.session_principal(shared, "gh-100") is None
    # A session shared with another tenant survives, minus the deleted grant.
    assert identity.session_principal(shared, "gh-200")["tenant_id"] == "gh-200"
    assert identity.tenant_status("gh-100") == "disabled"
    # The other tenant is untouched.
    other = snapshot(world, "solo")
    assert len(other["runs"]) == 2 and len(other["raw"]) == 2 and len(other["decisions"]) == 2 and other["feedback"]
    assert identity.tenant_repositories("gh-200") == ["solo/app"]


def test_deleting_twice_is_a_no_op(world):
    delete_tenant_data("gh-100", store=world["store"], identity=world["identity"])
    again = delete_tenant_data("gh-100", store=world["store"], identity=world["identity"])
    assert all(value == 0 for value in again.values())


def test_installation_deleted_webhook_erases_the_tenant(world):
    identity = world["identity"]
    payload = {"action": "deleted", "installation": {"id": 100, "account": {"id": 100, "login": "acme", "type": "Organization"}}}
    result = handle_installation_event("installation", payload, identity)
    assert result["decision"] == "tenant_deleted" and result["deleted"]["runs"] >= 2
    assert not any(snapshot(world, "acme").values())
    assert identity.tenant_status("gh-100") == "disabled"


def test_suspend_keeps_the_data(world):
    payload = {"action": "suspend", "installation": {"id": 100, "account": {"id": 100, "login": "acme", "type": "Organization"}}}
    assert handle_installation_event("installation", payload, world["identity"])["decision"] == "tenant_disabled"
    assert len(snapshot(world, "acme")["runs"]) == 2


# Operator endpoint.


@pytest.fixture()
def api(world, monkeypatch):
    identity = world["identity"]
    monkeypatch.setenv("RAPHAEL_GITHUB_WEBHOOK_SECRET", "x")
    monkeypatch.setenv("RAPHAEL_WEBHOOK_TOKEN_SECRET", "y" * 20)
    operator = identity.create_session(1, "octo", {"gh-100": "operator"})
    reader = identity.create_session(2, "viewer", {"gh-100": "reader"})
    return {
        **world,
        "client": TestClient(create_app()),
        "operator": {"Authorization": f"Bearer {operator}"},
        "reader": {"Authorization": f"Bearer {reader}"},
    }


def test_delete_endpoint_requires_an_operator_session(api):
    client = api["client"]
    assert client.request("DELETE", "/v1/tenant", json={"confirm": "gh-100"}).status_code == 401
    assert client.request("DELETE", "/v1/tenant", json={"confirm": "gh-100"}, headers=api["reader"]).status_code == 403
    assert len(snapshot(api, "acme")["runs"]) == 2


@pytest.mark.parametrize("body", [None, {}, {"confirm": "gh-200"}, {"confirm": "yes"}, ["gh-100"]])
def test_delete_endpoint_requires_the_tenant_id_as_confirmation(api, body):
    response = api["client"].request("DELETE", "/v1/tenant", json=body, headers=api["operator"])
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_request"
    assert len(snapshot(api, "acme")["runs"]) == 2 and len(snapshot(api, "solo")["runs"]) == 2


def test_delete_endpoint_erases_only_the_callers_tenant(api):
    response = api["client"].request("DELETE", "/v1/tenant", json={"confirm": "gh-100"}, headers=api["operator"])
    assert response.status_code == 200, response.text
    assert response.json()["deleted"] is True and response.json()["counts"]["runs"] >= 2
    assert not any(snapshot(api, "acme").values())
    assert len(snapshot(api, "solo")["runs"]) == 2
    assert api["client"].get("/v1/runs", headers=api["operator"]).status_code == 401  # the session is gone


def test_delete_endpoint_is_rate_limited(api, monkeypatch):
    monkeypatch.setenv("RAPHAEL_RATE_DELETIONS_PER_TENANT_PER_HOUR", "1")
    from raphael_agent import quotas

    quotas._MEMORY._data.clear()
    client = api["client"]
    assert client.request("DELETE", "/v1/tenant", json={"confirm": "wrong"}, headers=api["operator"]).status_code == 400
    limited = client.request("DELETE", "/v1/tenant", json={"confirm": "wrong"}, headers=api["operator"])
    assert limited.status_code == 429 and int(limited.headers["retry-after"]) >= 1


# Retention.


def test_retention_drops_old_runs_and_evidence_only(world):
    store = world["store"]
    old = (datetime.now(timezone.utc) - timedelta(days=120)).isoformat()
    stale = run_doc("run-acme-stale", "gh-100", "acme", "api", updated=old)
    stale["trigger"]["raw_ref"] = store.save_raw_event("ev-run-acme-stale", {"old": True})
    store.save_run(stale)
    counts = purge_expired(90, store=store, identity=world["identity"])
    assert counts["runs"] >= 1
    assert store.get_run("run-acme-stale") is None
    assert not [p for p in (world["tmp"] / "raw_events").glob("*stale*")]
    assert len(snapshot(world, "acme")["runs"]) == 2 and len(snapshot(world, "solo")["runs"]) == 2


def test_retention_prunes_long_expired_sessions(world):
    identity = world["identity"]
    live = identity.create_session(1, "octo", {"gh-100": "operator"})
    assert purge_expired(90, store=world["store"], identity=identity)["identity_sessions"] == 0
    assert identity.session_principal(live, None) is not None
    import sqlite3

    with sqlite3.connect(identity.path) as conn:
        conn.execute("UPDATE sessions SET expires_at = ?", ((datetime.now(timezone.utc) - timedelta(days=200)).isoformat(),))
    assert purge_expired(90, store=world["store"], identity=identity)["identity_sessions"] == 1


def test_retention_days_is_configurable(monkeypatch):
    monkeypatch.delenv("RAPHAEL_RETENTION_DAYS", raising=False)
    assert retention_days() == 90
    monkeypatch.setenv("RAPHAEL_RETENTION_DAYS", "30")
    assert retention_days() == 30
    monkeypatch.setenv("RAPHAEL_RETENTION_DAYS", "garbage")
    assert retention_days() == 90
    monkeypatch.setenv("RAPHAEL_RETENTION_DAYS", "0")
    assert retention_days() == 0
    assert purge_expired() == {}  # 0 disables the job
