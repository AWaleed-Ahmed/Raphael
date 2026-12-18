"""Public hardening on the Supabase backend: shared limiter state, erasure, retention.

Skipped unless RAPHAEL_TEST_DATABASE_URL is set.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import threading

import pytest
from starlette.testclient import TestClient

from tests.supabase_testdb import query, requires_test_db, use_test_database

pytestmark = requires_test_db

SECRET = "gh-secret"


@pytest.fixture
def db(monkeypatch, tmp_path):
    use_test_database(monkeypatch)
    monkeypatch.setenv("RAPHAEL_AGENT_STORE", "supabase")
    monkeypatch.setenv("RAPHAEL_IDENTITY_STORE", "supabase")
    monkeypatch.setenv("RAPHAEL_AGENT_DATA_DIR", str(tmp_path / "unused"))
    monkeypatch.setenv("RAPHAEL_GITHUB_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("RAPHAEL_WEBHOOK_TOKEN_SECRET", "t" * 24)
    monkeypatch.delenv("RAPHAEL_AUTH_SOURCE", raising=False)
    monkeypatch.delenv("RAPHAEL_ALLOW_INSECURE_LOCAL", raising=False)
    from raphael_agent.identity import open_identity_store

    return open_identity_store()


# Limiter state is shared by every instance.


def test_limiter_counts_across_two_store_instances(db, monkeypatch):
    from raphael_agent.quotas import RateLimited, RateLimiter, SupabaseBackend

    monkeypatch.setenv("RAPHAEL_RATE_RUNS_PER_TENANT_PER_MIN", "5")
    clock = [10_000.0]
    first = RateLimiter(SupabaseBackend(), now_fn=lambda: clock[0])
    second = RateLimiter(SupabaseBackend(), now_fn=lambda: clock[0])
    for limiter in (first, second, first, second, first):
        limiter.hit("runs_create", "gh-1")
    for limiter in (first, second):
        with pytest.raises(RateLimited) as hit:
            limiter.hit("runs_create", "gh-1")
        assert 1 <= hit.value.retry_after <= 60
    first.hit("runs_create", "gh-2")  # other tenants keep their own bucket
    clock[0] += 60
    second.hit("runs_create", "gh-1")  # next window
    assert query("SELECT count(*) FROM raphael_core.kv WHERE namespace = 'rate_limit'")[0][0] == 2  # one row per bucket


def test_limiter_is_exact_under_concurrent_instances(db, monkeypatch):
    from raphael_agent.quotas import RateLimited, RateLimiter, SupabaseBackend

    monkeypatch.setenv("RAPHAEL_QUOTA_RUNS_PER_TENANT_PER_DAY", "7")
    allowed, denied = [], []

    def worker() -> None:
        limiter = RateLimiter(SupabaseBackend(), now_fn=lambda: 5_000_000.0)
        for _ in range(4):
            try:
                limiter.hit("runs_daily", "gh-1")
                allowed.append(1)
            except RateLimited:
                denied.append(1)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    assert (len(allowed), len(denied)) == (7, 9)


def test_stale_counters_are_pruned(db):
    from raphael_agent.quotas import RateLimiter, SupabaseBackend, prune_counters

    RateLimiter(SupabaseBackend()).hit("runs_create", "gh-1")
    assert prune_counters() == 0
    execute("UPDATE raphael_core.kv SET updated_at = now() - interval '3 days'")
    assert prune_counters() == 1


def test_enforcement_uses_supabase_state_over_http(db, monkeypatch):
    from raphael_agent.http_api.app import create_app

    monkeypatch.setenv("RAPHAEL_RATE_LIMITS", "1")
    monkeypatch.setenv("RAPHAEL_RATE_WEBHOOK_PER_IP_PER_MIN", "2")
    # Two app instances, as two serverless instances would be.
    a, b = TestClient(create_app()), TestClient(create_app())
    assert a.post("/v1/webhooks/datadog", json={}).status_code == 401
    assert b.post("/v1/webhooks/datadog", json={}).status_code == 401
    limited = a.post("/v1/webhooks/datadog", json={})
    assert limited.status_code == 429 and int(limited.headers["retry-after"]) >= 1
    assert b.post("/v1/webhooks/datadog", json={}).status_code == 429


# Erasure.


def execute(sql: str, params: tuple = ()) -> None:
    import os

    import psycopg

    with psycopg.connect(os.environ["RAPHAEL_DATABASE_URL"], autocommit=True) as conn:
        conn.execute(sql, params)


def populate(db, owner: str, account: int) -> None:
    from raphael_agent.feedback import default_feedback_recorder
    from raphael_agent.store import open_run_store
    from raphael_agent.store.supabase_kv import append_event, kv_put

    tenant, repo = f"gh-{account}", f"{owner}/api"
    db.upsert_tenant(tenant, installation_id=account, github_account_id=account, github_login=owner, account_type="Organization")
    db.set_tenant_repos(tenant, [repo])
    db.create_connector(tenant, label="ci")
    db.create_session(account, f"user-{owner}", {tenant: "operator"})
    store = open_run_store()
    for index in range(2):
        run_id = f"run-{owner}-{index}"
        raw_ref = store.save_raw_event(f"{owner}-ev-{index}", {"owner": owner})
        store.save_run(
            {
                "run_id": run_id, "tenant_id": tenant, "status": "running", "updated_at": "2026-12-01T00:00:00Z",
                "repository": {"owner": owner, "name": "api"}, "commit_sha": "a" * 40,
                "trigger": {"kind": "manual_ui", "event_id": f"{owner}-ev-{index}", "raw_ref": raw_ref},
            }
        )
        store.append_decision(
            {"decision": "accepted", "event_id": f"{owner}-ev-{index}", "run_id": run_id,
             "repository": {"owner": owner, "name": "api"}, "decided_at": "2026-12-01T00:00:00Z"}
        )
        default_feedback_recorder().record({"run_id": run_id, "outcome": "accepted", "source": "manual"})
        append_event("interface_actions", {"action_id": f"act-{run_id}", "kind": "create", "result": {"run_id": run_id}})
        kv_put("check_runs", run_id, {"check_run_id": 1})
        kv_put("terminal_comments", run_id, {"status": "failed"})
        import os

        import psycopg

        with psycopg.connect(os.environ["RAPHAEL_DATABASE_URL"], autocommit=True) as conn:
            conn.execute(
                "INSERT INTO raphael_core.final_patches (run_id, key_id, nonce, ciphertext, digest) VALUES (%s, %s, %s, %s, %s)",
                (run_id, "k" * 16, b"n" * 12, b"c" * 32, "d" * 64),
            )
    # Pull-request feedback names the repository rather than a run.
    default_feedback_recorder().record(
        {"outcome": "merged", "source": "github_webhook", "repository": {"owner": owner, "name": "api"}, "pull_request_number": 7}
    )
    kv_put("github_command_rate", f"{repo}|someone", ["2026-12-01T00:00:00Z"])
    kv_put("github_command_idempotency", f"comment:{owner}", {"run_id": f"run-{owner}-0"})
    # A rejected event leaves a decision and a raw event but no run.
    store.save_raw_event(f"{owner}-rejected", {"owner": owner})
    store.append_decision(
        {"decision": "cooldown", "event_id": f"{owner}-rejected", "repository": {"owner": owner, "name": "api"},
         "decided_at": "2026-12-01T00:00:00Z"}
    )


def rows_naming(owner: str, account: int) -> dict[str, int]:
    """Count rows in every core table that still refer to the tenant."""
    like, tenant = f"%{owner}%", f"gh-{account}"
    checks = {
        "runs": ("SELECT count(*) FROM raphael_core.runs WHERE tenant_id = %s OR payload::text LIKE %s", (tenant, like)),
        "raw_events": ("SELECT count(*) FROM raphael_core.raw_events WHERE event_id LIKE %s", (like,)),
        "decisions": ("SELECT count(*) FROM raphael_core.decisions WHERE payload::text LIKE %s", (like,)),
        "events": ("SELECT count(*) FROM raphael_core.events WHERE payload::text LIKE %s", (like,)),
        "kv": ("SELECT count(*) FROM raphael_core.kv WHERE key LIKE %s OR value::text LIKE %s", (like, like)),
        "final_patches": ("SELECT count(*) FROM raphael_core.final_patches WHERE run_id LIKE %s", (like,)),
        "connectors": ("SELECT count(*) FROM raphael_core.connectors WHERE tenant_id = %s", (tenant,)),
        "session_access": ("SELECT count(*) FROM raphael_core.session_access WHERE tenant_id = %s", (tenant,)),
        "tenant_repos": ("SELECT count(*) FROM raphael_core.tenant_repos WHERE tenant_id = %s", (tenant,)),
        "orphan_sessions": (
            "SELECT count(*) FROM raphael_core.sessions s JOIN raphael_core.users u USING (github_user_id) "
            "WHERE u.github_login = %s", (f"user-{owner}",)),
    }
    return {name: query(sql, params)[0][0] for name, (sql, params) in checks.items()}


def test_deletion_leaves_nothing_for_the_tenant_in_any_table(db):
    from raphael_agent.tenant_data import delete_tenant_data

    populate(db, "acme", 100)
    populate(db, "solo", 200)
    before = rows_naming("acme", 100)
    assert all(count > 0 for count in before.values()), before
    solo_before = rows_naming("solo", 200)

    counts = delete_tenant_data("gh-100")

    assert counts["runs"] == 2 and counts["identity_connectors"] == 1
    assert rows_naming("acme", 100) == {name: 0 for name in before}
    assert rows_naming("solo", 200) == solo_before  # nothing of the other tenant is touched
    assert db.tenant_status("gh-100") == "disabled"
    assert query("SELECT github_login, installation_id FROM raphael_core.tenants WHERE tenant_id = 'gh-100'") == [(None, None)]
    again = delete_tenant_data("gh-100")
    assert all(value == 0 for value in again.values())


def operator_client(db, tenant: str):
    from raphael_agent.http_api.app import create_app

    token = db.create_session(900, "operator", {tenant: "operator"})
    return TestClient(create_app()), {"Authorization": f"Bearer {token}"}


def test_delete_endpoint_erases_a_supabase_tenant(db):
    populate(db, "acme", 100)
    populate(db, "solo", 200)
    client, headers = operator_client(db, "gh-100")
    assert client.request("DELETE", "/v1/tenant", json={"confirm": "nope"}, headers=headers).status_code == 400
    assert rows_naming("acme", 100)["runs"] > 0
    response = client.request("DELETE", "/v1/tenant", json={"confirm": "gh-100"}, headers=headers)
    assert response.status_code == 200, response.text
    after = rows_naming("acme", 100)
    assert after == {name: 0 for name in after}
    assert rows_naming("solo", 200)["runs"] > 0


def test_installation_deleted_webhook_erases_a_supabase_tenant(db):
    from raphael_agent.http_api.app import create_app

    populate(db, "acme", 100)
    populate(db, "solo", 200)
    body = json.dumps(
        {"action": "deleted", "installation": {"id": 100, "account": {"id": 100, "login": "acme", "type": "Organization"}}}
    ).encode()
    signature = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    response = TestClient(create_app()).post(
        "/v1/webhooks/github", content=body,
        headers={"X-GitHub-Event": "installation", "X-GitHub-Delivery": "d-1", "X-Hub-Signature-256": signature},
    )
    assert response.status_code == 202 and response.json()["decision"] == "tenant_deleted"
    after = rows_naming("acme", 100)
    assert after == {name: 0 for name in after}
    assert rows_naming("solo", 200)["runs"] > 0


# Retention.


def age_everything(days: int) -> None:
    for table, column in (
        ("runs", "stored_at"), ("raw_events", "stored_at"), ("decisions", "stored_at"),
        ("events", "created_at"), ("kv", "updated_at"),
    ):
        execute(f"UPDATE raphael_core.{table} SET {column} = now() - make_interval(days => %s)", (days,))


def test_retention_drops_only_what_is_older_than_the_window(db):
    from raphael_agent.tenant_data import purge_expired

    populate(db, "acme", 100)
    age_everything(120)
    populate(db, "solo", 200)  # fresh data written after the old data was aged
    counts = purge_expired(90)
    assert counts["runs"] == 2
    acme, solo = rows_naming("acme", 100), rows_naming("solo", 200)
    for table in ("runs", "raw_events", "decisions", "events", "final_patches"):
        assert acme[table] == 0, table
        assert solo[table] > 0, table
    assert acme["kv"] == 0 and solo["kv"] > 0
    # Identity rows are not data-age targets: the tenant itself stays installed.
    assert acme["connectors"] == 1 and acme["tenant_repos"] == 1


def test_retention_uses_the_configured_window(db, monkeypatch):
    from raphael_agent.tenant_data import purge_expired

    populate(db, "acme", 100)
    age_everything(40)
    assert purge_expired(90).get("runs", 0) == 0
    monkeypatch.setenv("RAPHAEL_RETENTION_DAYS", "30")
    assert purge_expired()["runs"] == 2


def test_retention_prunes_expired_sessions_and_oauth_states(db):
    live = db.create_session(1, "octo", {})
    state = db.create_oauth_state()
    execute("UPDATE raphael_core.sessions SET expires_at = %s WHERE token_sha256 <> %s", ("2020-01-01T00:00:00+00:00", "x"))
    execute("UPDATE raphael_core.oauth_states SET expires_at = %s", ("2020-01-01T00:00:00+00:00",))
    from raphael_agent.tenant_data import purge_expired

    counts = purge_expired(90)
    assert counts["identity_sessions"] == 1 and counts["identity_oauth_states"] == 1
    assert live and state


def test_keepalive_runs_the_retention_job(db, monkeypatch):
    from starlette.applications import Starlette
    from starlette.routing import Route

    from raphael_dispatch.keepalive import PATH, keepalive

    populate(db, "acme", 100)
    age_everything(200)
    monkeypatch.setenv("CRON_SECRET", "cron-secret-value")
    client = TestClient(Starlette(routes=[Route(PATH, keepalive, methods=["GET"])]))
    response = client.get(PATH, headers={"Authorization": "Bearer cron-secret-value"})
    assert response.status_code == 200
    assert response.json()["ok"] is True and response.json()["retention"]["runs"] == 2
    assert rows_naming("acme", 100)["runs"] == 0


def test_a_failing_retention_job_does_not_fail_the_keepalive(db, monkeypatch):
    from starlette.applications import Starlette
    from starlette.routing import Route

    from raphael_dispatch import keepalive as module

    monkeypatch.setenv("CRON_SECRET", "cron-secret-value")
    monkeypatch.setattr(module, "_retention", lambda: (_ for _ in ()).throw(RuntimeError("secret-host")))
    client = TestClient(Starlette(routes=[Route(module.PATH, module.keepalive, methods=["GET"])]))
    response = client.get(module.PATH, headers={"Authorization": "Bearer cron-secret-value"})
    assert response.status_code == 200 and response.json() == {"ok": True, "retention": "failed"}
    assert "secret-host" not in response.text
