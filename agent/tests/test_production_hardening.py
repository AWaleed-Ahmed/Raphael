"""Public hardening: webhook authenticity, readiness, TLS, rate limits and quotas (local stores)."""

from __future__ import annotations

import hashlib
import hmac
import json

import pytest
from starlette.testclient import TestClient

from raphael_agent import quotas
from raphael_agent.http_api.app import create_app
from raphael_agent.identity import IdentityStore
from raphael_agent.production import (
    ProductionConfigError,
    assert_production_ready,
    production_problems,
    webhook_token_for,
)
from raphael_agent.quotas import MemoryBackend, RateLimited, RateLimiter

GITHUB_SECRET = "gh-secret-for-tests"
TOKEN_SECRET = "webhook-token-secret-0123456789"
WEBHOOK_ROUTES = ("k8s", "alertmanager", "datadog", "cloudwatch")
ALERT = {
    "alerts": [
        {
            "status": "firing",
            "labels": {
                "alertname": "LatencySpike",
                "service": "orders-api",
                "namespace": "staging",
                "commit_sha": "def123456789",
                "repo_owner": "acme",
                "repo_name": "api",
            },
            "annotations": {"summary": "P99 latency > 2000ms"},
        }
    ]
}


@pytest.fixture()
def prod(tmp_path, monkeypatch):
    """Production profile with a tenant, an operator session and every secret set."""
    monkeypatch.setenv("RAPHAEL_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("RAPHAEL_AUTH_SOURCE", "db")
    monkeypatch.setenv("RAPHAEL_GITHUB_WEBHOOK_SECRET", GITHUB_SECRET)
    monkeypatch.setenv("RAPHAEL_WEBHOOK_TOKEN_SECRET", TOKEN_SECRET)
    monkeypatch.setenv("RAPHAEL_AUTO_RUN_GRAPH", "0")
    for name in (
        "RAPHAEL_ALLOW_INSECURE_LOCAL", "RAPHAEL_INTERFACE_TOKEN", "RAPHAEL_INTERFACE_TOKENS",
        "RAPHAEL_IDENTITY_DB", "RAPHAEL_RATE_LIMITS", "RAPHAEL_RUNTIME", "VERCEL",
        "RAPHAEL_TRUSTED_TLS_PROXY", "RAPHAEL_AGENT_STORE", "RAPHAEL_IDENTITY_STORE",
    ):
        monkeypatch.delenv(name, raising=False)
    quotas._MEMORY._data.clear()
    store = IdentityStore()
    store.upsert_tenant("gh-100", installation_id=1, github_account_id=100, github_login="acme", account_type="Organization")
    store.set_tenant_repos("gh-100", ["acme/api"])
    operator = store.create_session(1, "octo", {"gh-100": "operator"})
    reader = store.create_session(2, "viewer", {"gh-100": "reader"})
    return {
        "client": TestClient(create_app()),
        "store": store,
        "operator": {"Authorization": f"Bearer {operator}"},
        "reader": {"Authorization": f"Bearer {reader}"},
    }


def signed(body: bytes, secret: str = GITHUB_SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


# Webhook authenticity in production.


@pytest.mark.parametrize("route", WEBHOOK_ROUTES)
def test_non_github_webhooks_reject_unauthenticated_requests(prod, route):
    response = prod["client"].post(f"/v1/webhooks/{route}", json=ALERT)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


@pytest.mark.parametrize("route", WEBHOOK_ROUTES)
@pytest.mark.parametrize(
    "bearer",
    ["rw_gh-100.deadbeef", "rw_gh-100", "rw_.abc", "rw_gh-999." + "0" * 64, "not-a-token", "rs_nope", "rc_nope"],
)
def test_non_github_webhooks_reject_bad_bearers(prod, route, bearer):
    response = prod["client"].post(
        f"/v1/webhooks/{route}", json=ALERT, headers={"Authorization": f"Bearer {bearer}"}
    )
    assert response.status_code == 401


def test_webhook_token_of_a_disabled_tenant_is_rejected(prod):
    token = webhook_token_for("gh-100")
    prod["store"].disable_tenant("gh-100")
    response = prod["client"].post(
        "/v1/webhooks/alertmanager", json=ALERT, headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 401


def test_webhook_tokens_cannot_be_forged_with_another_secret(prod, monkeypatch):
    monkeypatch.setenv("RAPHAEL_WEBHOOK_TOKEN_SECRET", "a-different-secret-0123456789")
    forged = webhook_token_for("gh-100")
    monkeypatch.setenv("RAPHAEL_WEBHOOK_TOKEN_SECRET", TOKEN_SECRET)
    response = prod["client"].post(
        "/v1/webhooks/alertmanager", json=ALERT, headers={"Authorization": f"Bearer {forged}"}
    )
    assert response.status_code == 401


def test_valid_tenant_webhook_token_is_accepted_and_scoped(prod):
    token = webhook_token_for("gh-100")
    response = prod["client"].post(
        "/v1/webhooks/alertmanager", json=ALERT, headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 202, response.text
    other = json.loads(json.dumps(ALERT))
    other["alerts"][0]["labels"]["repo_name"] = "elsewhere"
    denied = prod["client"].post(
        "/v1/webhooks/alertmanager", json=other, headers={"Authorization": f"Bearer {token}"}
    )
    assert denied.status_code == 403  # repository outside the tenant's installation


def test_webhook_token_works_on_webhook_routes_only(prod):
    headers = {"Authorization": f"Bearer {webhook_token_for('gh-100')}"}
    client = prod["client"]
    assert client.get("/v1/runs", headers=headers).status_code == 401
    assert client.get("/v1/metrics", headers=headers).status_code == 401
    assert client.post("/v1/connectors", json={}, headers=headers).status_code == 401
    assert client.request("DELETE", "/v1/tenant", json={"confirm": "gh-100"}, headers=headers).status_code == 401


def test_github_webhook_rejects_unsigned_and_badly_signed_requests(prod):
    body = json.dumps({"zen": "x"}).encode()
    base = {"X-GitHub-Event": "ping", "X-GitHub-Delivery": "d-1", "Content-Type": "application/json"}
    client = prod["client"]
    assert client.post("/v1/webhooks/github", content=body, headers=base).status_code == 401
    bad = {**base, "X-Hub-Signature-256": signed(body, "wrong-secret")}
    assert client.post("/v1/webhooks/github", content=body, headers=bad).status_code == 401
    malformed = {**base, "X-Hub-Signature-256": "md5=abc"}
    assert client.post("/v1/webhooks/github", content=body, headers=malformed).status_code == 401


@pytest.mark.parametrize("event", ["issue_comment", "pull_request", "workflow_run", "installation"])
def test_github_webhook_rejects_unsigned_requests_for_every_event(prod, event):
    body = json.dumps({"action": "created"}).encode()
    response = prod["client"].post(
        "/v1/webhooks/github",
        content=body,
        headers={"X-GitHub-Event": event, "X-GitHub-Delivery": "d-1"},
    )
    assert response.status_code == 401


def test_github_webhook_fails_closed_without_a_secret_in_production(prod, monkeypatch):
    monkeypatch.delenv("RAPHAEL_GITHUB_WEBHOOK_SECRET")
    body = b"{}"
    response = prod["client"].post(
        "/v1/webhooks/github",
        content=body,
        headers={"X-GitHub-Event": "ping", "X-Hub-Signature-256": signed(body)},
    )
    assert response.status_code == 401


def test_operator_gets_the_tenant_webhook_token_and_readers_do_not(prod):
    client = prod["client"]
    assert client.get("/v1/webhook-token").status_code == 401
    assert client.get("/v1/webhook-token", headers=prod["reader"]).status_code == 403
    ok = client.get("/v1/webhook-token", headers=prod["operator"])
    assert ok.status_code == 200
    assert ok.json()["token"] == webhook_token_for("gh-100")
    assert ok.headers["cache-control"] == "no-store"


# Readiness and transport.


def test_health_fails_loudly_when_a_required_secret_is_missing(prod, monkeypatch):
    assert prod["client"].get("/health").status_code == 200
    monkeypatch.delenv("RAPHAEL_GITHUB_WEBHOOK_SECRET")
    response = prod["client"].get("/health")
    assert response.status_code == 503
    body = response.json()
    assert body["ok"] is False
    assert any("RAPHAEL_GITHUB_WEBHOOK_SECRET" in problem for problem in body["problems"])


def test_readiness_names_every_missing_secret(prod, monkeypatch):
    monkeypatch.delenv("RAPHAEL_GITHUB_WEBHOOK_SECRET")
    monkeypatch.setenv("RAPHAEL_WEBHOOK_TOKEN_SECRET", "short")
    monkeypatch.setenv("RAPHAEL_AGENT_STORE", "supabase")
    monkeypatch.delenv("RAPHAEL_DATABASE_URL", raising=False)
    monkeypatch.setenv("RAPHAEL_ALLOW_INSECURE_LOCAL", "1")
    text = " | ".join(production_problems())
    for needle in ("RAPHAEL_GITHUB_WEBHOOK_SECRET", "RAPHAEL_WEBHOOK_TOKEN_SECRET", "RAPHAEL_DATABASE_URL",
                   "RAPHAEL_ALLOW_INSECURE_LOCAL"):
        assert needle in text
    with pytest.raises(ProductionConfigError):
        assert_production_ready()


def test_nothing_is_required_outside_the_production_profile(monkeypatch):
    monkeypatch.delenv("RAPHAEL_AUTH_SOURCE", raising=False)
    monkeypatch.delenv("RAPHAEL_GITHUB_WEBHOOK_SECRET", raising=False)
    assert production_problems(listening=True) == []
    assert_production_ready(listening=True)


def test_production_refuses_plain_http_unless_behind_a_tls_proxy(prod, monkeypatch):
    assert_production_ready()  # imported by a runtime: no socket of its own
    with pytest.raises(ProductionConfigError, match="plain HTTP"):
        assert_production_ready(listening=True)
    monkeypatch.setenv("RAPHAEL_TRUSTED_TLS_PROXY", "1")
    assert_production_ready(listening=True)
    monkeypatch.delenv("RAPHAEL_TRUSTED_TLS_PROXY")
    monkeypatch.setenv("RAPHAEL_RUNTIME", "vercel")
    assert_production_ready(listening=True)
    monkeypatch.delenv("RAPHAEL_RUNTIME")
    monkeypatch.setenv("RAPHAEL_TLS_CERT_FILE", "/tls/cert.pem")
    monkeypatch.setenv("RAPHAEL_TLS_KEY_FILE", "/tls/key.pem")
    assert_production_ready(listening=True)


def test_main_refuses_to_start_on_plain_http(prod, monkeypatch):
    import importlib

    app_module = importlib.import_module("raphael_agent.http_api.app")

    monkeypatch.setattr("uvicorn.run", lambda *args, **kwargs: pytest.fail("must not start"))
    with pytest.raises(ProductionConfigError, match="plain HTTP"):
        app_module.main()


def test_forwarded_plain_http_is_rejected_in_production(prod):
    client = TestClient(create_app(), client=("203.0.113.9", 5000))
    headers = {**prod["operator"], "X-Forwarded-Proto": "http"}
    response = client.get("/v1/runs", headers=headers)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "https_required"
    https = client.get("/v1/runs", headers={**prod["operator"], "X-Forwarded-Proto": "https"})
    assert https.status_code == 200
    body = b"{}"
    hook = client.post(
        "/v1/webhooks/github", content=body,
        headers={"X-GitHub-Event": "ping", "X-Hub-Signature-256": signed(body), "X-Forwarded-Proto": "http"},
    )
    assert hook.status_code == 400


# Rate limits and quotas.


def test_fixed_window_counts_and_resets():
    clock = [1000.0]
    limiter = RateLimiter(MemoryBackend(), now_fn=lambda: clock[0])
    for _ in range(20):
        limiter.hit("runs_create", "gh-1")
    with pytest.raises(RateLimited) as hit:
        limiter.hit("runs_create", "gh-1")
    assert 1 <= hit.value.retry_after <= 60
    limiter.hit("runs_create", "gh-2")  # other tenants are unaffected
    clock[0] += 60
    limiter.hit("runs_create", "gh-1")  # the next window starts clean


def test_bad_limit_values_fall_back_to_defaults(monkeypatch):
    monkeypatch.setenv("RAPHAEL_RATE_RUNS_PER_TENANT_PER_MIN", "nonsense")
    assert quotas.limit_for("runs_create") == (20, 60)
    monkeypatch.setenv("RAPHAEL_RATE_RUNS_PER_TENANT_PER_MIN", "0")
    assert quotas.limit_for("runs_create") == (20, 60)
    monkeypatch.setenv("RAPHAEL_RATE_RUNS_PER_TENANT_PER_MIN", "5")
    assert quotas.limit_for("runs_create") == (5, 60)


def test_enforcement_is_off_outside_production_and_overridable(monkeypatch):
    monkeypatch.delenv("RAPHAEL_AUTH_SOURCE", raising=False)
    monkeypatch.delenv("RAPHAEL_RATE_LIMITS", raising=False)
    assert quotas.enabled() is False
    monkeypatch.setenv("RAPHAEL_RATE_LIMITS", "1")
    assert quotas.enabled() is True
    monkeypatch.setenv("RAPHAEL_AUTH_SOURCE", "db")
    monkeypatch.setenv("RAPHAEL_RATE_LIMITS", "0")
    assert quotas.enabled() is False


def assert_429(response):
    assert response.status_code == 429, response.text
    assert response.json()["error"]["code"] == "rate_limited"
    assert response.json()["error"]["retryable"] is True
    assert int(response.headers["retry-after"]) >= 1


def test_webhook_intake_is_limited_per_ip_before_authentication(prod, monkeypatch):
    monkeypatch.setenv("RAPHAEL_RATE_WEBHOOK_PER_IP_PER_MIN", "2")
    client = prod["client"]
    for _ in range(2):
        assert client.post("/v1/webhooks/alertmanager", json=ALERT).status_code == 401
    assert_429(client.post("/v1/webhooks/alertmanager", json=ALERT))
    body = b"{}"
    assert_429(client.post("/v1/webhooks/github", content=body, headers={"X-GitHub-Event": "ping"}))


def test_webhook_intake_is_limited_per_tenant(prod, monkeypatch):
    monkeypatch.setenv("RAPHAEL_RATE_WEBHOOK_PER_TENANT_PER_MIN", "2")
    headers = {"Authorization": f"Bearer {webhook_token_for('gh-100')}"}
    client = prod["client"]
    statuses = [client.post("/v1/webhooks/datadog", json={}, headers=headers).status_code for _ in range(2)]
    assert 429 not in statuses
    assert_429(client.post("/v1/webhooks/datadog", json={}, headers=headers))


def test_github_webhook_is_limited_per_tenant(prod, monkeypatch):
    monkeypatch.setenv("RAPHAEL_RATE_WEBHOOK_PER_TENANT_PER_MIN", "1")
    payload = {"installation": {"id": 1}, "repository": {"owner": {"login": "acme"}, "name": "api"}}
    body = json.dumps(payload).encode()
    headers = {"X-GitHub-Event": "ping", "X-GitHub-Delivery": "d", "X-Hub-Signature-256": signed(body)}
    client = prod["client"]
    assert client.post("/v1/webhooks/github", content=body, headers=headers).status_code != 429
    assert_429(client.post("/v1/webhooks/github", content=body, headers=headers))


def create_body(action_id: str) -> dict:
    return {
        "trigger_kind": "manual_ui",
        "action_id": action_id,
        "repository": {"owner": "acme", "name": "api"},
        "commit_sha": "abcdef1234567",
        "sandbox_mode": "recorded_stub",
    }


def test_run_creation_is_limited_per_tenant(prod, monkeypatch):
    monkeypatch.setenv("RAPHAEL_RATE_RUNS_PER_TENANT_PER_MIN", "2")
    client, headers = prod["client"], prod["operator"]
    for index in range(2):
        assert client.post("/v1/runs", json=create_body(f"a-{index}"), headers=headers).status_code in {200, 201, 409}
    assert_429(client.post("/v1/runs", json=create_body("a-3"), headers=headers))


def test_run_actions_are_limited_per_tenant(prod, monkeypatch):
    monkeypatch.setenv("RAPHAEL_RATE_ACTIONS_PER_TENANT_PER_MIN", "1")
    client, headers = prod["client"], prod["operator"]
    body = {"action_id": "x-1", "verb": "cancel"}
    assert client.post("/v1/runs/run-none/actions", json=body, headers=headers).status_code == 404
    assert_429(client.post("/v1/runs/run-none/actions", json=body, headers=headers))


def test_connector_creation_is_limited_per_tenant(prod, monkeypatch):
    monkeypatch.setenv("RAPHAEL_RATE_CONNECTORS_PER_TENANT_PER_HOUR", "2")
    client, headers = prod["client"], prod["operator"]
    for _ in range(2):
        assert client.post("/v1/connectors", json={"label": "ci"}, headers=headers).status_code == 201
    assert_429(client.post("/v1/connectors", json={"label": "ci"}, headers=headers))


def test_daily_run_cap_applies_to_every_creation_path(prod, monkeypatch):
    monkeypatch.setenv("RAPHAEL_QUOTA_RUNS_PER_TENANT_PER_DAY", "2")
    monkeypatch.setenv("RAPHAEL_INGEST_MAX_CONCURRENT_RUNS", "50")
    client = prod["client"]
    token = {"Authorization": f"Bearer {webhook_token_for('gh-100')}"}
    for index in range(2):
        alert = json.loads(json.dumps(ALERT))
        alert["alerts"][0]["labels"]["alertname"] = f"Alert{index}"
        alert["alerts"][0]["labels"]["commit_sha"] = f"{index}" * 12
        assert client.post("/v1/webhooks/alertmanager", json=alert, headers=token).status_code == 202
    capped = json.loads(json.dumps(ALERT))
    capped["alerts"][0]["labels"]["alertname"] = "Third"
    capped["alerts"][0]["labels"]["commit_sha"] = "c" * 12
    response = client.post("/v1/webhooks/alertmanager", json=capped, headers=token)
    assert_429(response)
    assert "quota" in response.json()["error"]["message"]
    # POST /v1/runs shares the same cap and reports the same envelope.
    assert_429(client.post("/v1/runs", json=create_body("capped"), headers=prod["operator"]))


def test_duplicate_events_do_not_spend_the_daily_cap(prod, monkeypatch):
    monkeypatch.setenv("RAPHAEL_QUOTA_RUNS_PER_TENANT_PER_DAY", "1")
    headers = {"Authorization": f"Bearer {webhook_token_for('gh-100')}"}
    client = prod["client"]
    assert client.post("/v1/webhooks/alertmanager", json=ALERT, headers=headers).status_code == 202
    again = client.post("/v1/webhooks/alertmanager", json=ALERT, headers=headers)
    assert again.status_code == 202  # deduplicated by ingest policy, never counted


def test_limits_are_off_in_local_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("RAPHAEL_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("RAPHAEL_AUTH_SOURCE", raising=False)
    monkeypatch.delenv("RAPHAEL_RATE_LIMITS", raising=False)
    monkeypatch.setenv("RAPHAEL_RATE_WEBHOOK_PER_IP_PER_MIN", "1")
    monkeypatch.setenv("RAPHAEL_ALLOW_INSECURE_LOCAL", "1")
    client = TestClient(create_app())
    assert all(client.post("/v1/webhooks/k8s", json={}).status_code != 429 for _ in range(5))
