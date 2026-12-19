"""Read APIs the console needs: installation on /v1/me, repositories, publish mode, run search, feedback history."""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient

from raphael_agent.http_api.app import create_app
from raphael_agent.identity import IdentityStore
from raphael_agent.store import open_run_store


def _run(run_id: str, tenant: str, owner: str, name: str, **extra) -> dict:
    return {
        "run_id": run_id, "tenant_id": tenant, "repository": {"owner": owner, "name": name},
        "commit_sha": "a" * 40, "status": "running", "created_at": "2026-11-18T00:00:00Z",
        "updated_at": "2026-11-18T00:00:00Z", **extra,
    }


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("RAPHAEL_AGENT_DATA_DIR", str(tmp_path))
    for name in ("RAPHAEL_IDENTITY_DB", "RAPHAEL_AUTH_SOURCE", "RAPHAEL_INTERFACE_TOKENS", "RAPHAEL_INTERFACE_TOKEN",
                 "RAPHAEL_ALLOW_INSECURE_LOCAL", "RAPHAEL_PARTNER_MODE", "RAPHAEL_PUBLISH_MODE",
                 "RAPHAEL_LIVE_PUBLISH_FAILURE_CLASSES"):
        monkeypatch.delenv(name, raising=False)
    store = IdentityStore()
    store.upsert_tenant("gh-100", installation_id=555, github_account_id=100, github_login="acme", account_type="Organization")
    store.set_tenant_repos("gh-100", ["acme/api", "acme/web"])
    runs = open_run_store()
    runs.save_run(_run("run-api", "gh-100", "acme", "api", status="escalated", terminal_reason="low confidence"))
    runs.save_run(_run("run-web", "gh-100", "acme", "web", pull_request_url="https://github.com/acme/web/pull/9"))
    runs.save_run(_run("ghw-1-gh-100", "gh-100", "acme", "api", status="cancelled", superseded_by="run-api"))
    token = store.create_session(7, "octo", {"gh-100": "reader"})
    return TestClient(create_app()), {"Authorization": f"Bearer {token}"}


def test_me_has_installation_id_and_publish_mode(env, monkeypatch):
    client, headers = env
    body = client.get("/v1/me", headers=headers).json()
    assert body["tenants"][0]["installation_id"] == 555
    assert body["publish_mode"] == "dry_run"
    monkeypatch.setenv("RAPHAEL_PARTNER_MODE", "allowlist")
    monkeypatch.setenv("RAPHAEL_PUBLISH_MODE", "live")
    assert client.get("/v1/me", headers=headers).json()["publish_mode"] == "dry_run"  # empty allowlist
    monkeypatch.setenv("RAPHAEL_LIVE_PUBLISH_FAILURE_CLASSES", "probe_misconfiguration")
    assert client.get("/v1/me", headers=headers).json()["publish_mode"] == "live"


def test_installation_repositories_for_current_tenant(env):
    client, headers = env
    body = client.get("/v1/installation/repositories", headers=headers).json()
    assert body["installation_id"] == 555
    assert [r["full_name"] for r in body["repositories"]] == ["acme/api", "acme/web"]
    assert client.get("/v1/installation/repositories").status_code in (401, 403)


def _ids(client, headers, **params) -> set[str]:
    response = client.get("/v1/runs", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return {r["run_id"] for r in response.json()["runs"]}


def test_runs_search_repo_owner_name_and_one_run_per_incident(env):
    client, headers = env
    assert _ids(client, headers) == {"run-api", "run-web"}  # the superseded ingest record is hidden
    assert _ids(client, headers, repo="acme/web") == {"run-web"}
    assert _ids(client, headers, repo="ACME/API") == {"run-api"}
    assert _ids(client, headers, repo="api") == {"run-api"}
    assert _ids(client, headers, repo="other/api") == set()
    assert _ids(client, headers, q="pull/9") == {"run-web"}
    assert _ids(client, headers, q="LOW CONFIDENCE") == {"run-api"}
    assert _ids(client, headers, q="acme/") == {"run-api", "run-web"}
    assert _ids(client, headers, q="nothing-matches") == set()


def test_feedback_history_on_run_and_endpoint(tmp_path, monkeypatch):
    monkeypatch.setenv("RAPHAEL_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("RAPHAEL_INTERFACE_TOKEN", raising=False)
    monkeypatch.delenv("RAPHAEL_INTERFACE_TOKENS", raising=False)
    monkeypatch.setenv("RAPHAEL_ALLOW_INSECURE_LOCAL", "1")
    open_run_store().save_run(_run("run-fb", "local-dev", "acme", "api", status="success_draft_pr_ready"))
    client = TestClient(create_app())
    assert client.get("/v1/runs/run-fb/feedback").json() == {"run_id": "run-fb", "feedback": []}
    for index, (outcome, notes) in enumerate((("edited", "changed the port"), ("accepted", None))):
        response = client.post("/v1/runs/run-fb/actions",
                               json={"verb": "feedback", "action_id": f"fb-{index}", "outcome": outcome, "notes": notes})
        assert response.status_code == 200, response.text
    feedback = client.get("/v1/runs/run-fb/feedback").json()["feedback"]
    assert [f["outcome"] for f in feedback] == ["edited", "accepted"]
    assert feedback[0]["notes"] == "changed the port" and "notes" not in feedback[1]
    assert all(f["event_id"] and f["recorded_at"] for f in feedback)
    assert client.get("/v1/runs/run-fb").json()["feedback_history"] == feedback
    assert client.get("/v1/runs/missing/feedback").status_code == 404
