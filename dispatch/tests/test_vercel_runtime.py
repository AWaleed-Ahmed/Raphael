"""Vercel mode, phase 5: entry point, keep-alive, lifespan and request-driven reaping."""

from __future__ import annotations

import importlib.util
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient

from raphael_agent.store import RunStore
from raphael_dispatch import app as dispatch_app_module
from raphael_dispatch import keepalive
from raphael_dispatch.app import create_app
from raphael_dispatch.orchestrator import Orchestrator
from tests.test_orchestrator import job_envelope

ROOT = Path(__file__).resolve().parents[2]


def load_entry():
    spec = importlib.util.spec_from_file_location("raphael_vercel_entry", ROOT / "api" / "index.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def keepalive_client(monkeypatch):
    calls: list[int] = []
    monkeypatch.setattr(keepalive, "_ping", lambda: calls.append(1))
    application = Starlette()
    application.router.routes.append(Route(keepalive.PATH, keepalive.keepalive, methods=["GET"]))
    return TestClient(application), calls


def test_keepalive_is_closed_without_a_cron_secret(keepalive_client, monkeypatch):
    client, calls = keepalive_client
    monkeypatch.delenv("CRON_SECRET", raising=False)
    assert client.get(keepalive.PATH, headers={"Authorization": "Bearer anything"}).status_code == 503
    assert calls == []


@pytest.mark.parametrize("header", [None, "Bearer wrong-secret-value", "s3cret-cron-value-123", "bearer s3cret-cron-value-123"])
def test_keepalive_rejects_missing_or_wrong_credentials(keepalive_client, monkeypatch, header):
    client, calls = keepalive_client
    monkeypatch.setenv("CRON_SECRET", "s3cret-cron-value-123")
    headers = {"Authorization": header} if header else {}
    assert client.get(keepalive.PATH, headers=headers).status_code == 401
    assert calls == []


def test_keepalive_with_the_cron_secret_pings_the_database(keepalive_client, monkeypatch):
    client, calls = keepalive_client
    monkeypatch.setenv("CRON_SECRET", "s3cret-cron-value-123")
    response = client.get(keepalive.PATH, headers={"Authorization": "Bearer s3cret-cron-value-123"})
    assert response.status_code == 200 and response.json() == {"ok": True}
    assert calls == [1]


def test_keepalive_hides_database_errors(monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "s3cret-cron-value-123")
    monkeypatch.setenv("RAPHAEL_DATABASE_URL", "postgresql://user:leaky-password@127.0.0.1:1/db")
    application = Starlette()
    application.router.routes.append(Route(keepalive.PATH, keepalive.keepalive, methods=["GET"]))
    response = TestClient(application).get(keepalive.PATH, headers={"Authorization": "Bearer s3cret-cron-value-123"})
    assert response.status_code == 503
    assert "leaky-password" not in response.text and "127.0.0.1" not in response.text


def test_entry_point_exports_the_combined_app_with_keepalive(monkeypatch):
    monkeypatch.delenv("CRON_SECRET", raising=False)
    entry = load_entry()
    paths = {getattr(route, "path", None) for route in entry.app.routes}
    assert {"/health", "/v1/webhooks/github", "/v1/tenants/{tenant_id}/jobs/next", "/v1/results", keepalive.PATH} <= paths
    assert TestClient(entry.app).get("/health").status_code == 200


def test_vercel_json_routes_everything_to_the_entry_and_keeps_alive_daily():
    config = json.loads((ROOT / "vercel.json").read_text())
    assert config["rewrites"] == [{"source": "/(.*)", "destination": "/api/index"}]
    assert set(config["functions"]) == {"api/index.py"}
    excluded = config["functions"]["api/index.py"]["excludeFiles"]
    for pattern in ("frontend/**", "agent/tests/**", "dispatch/tests/**", "models/**"):
        assert pattern in excluded
    (cron,) = config["crons"]
    assert cron["path"] == keepalive.PATH
    # Hobby plans allow at most one run per day: fixed minute and hour, every day.
    assert re.fullmatch(r"\d{1,2} \d{1,2} \* \* \*", cron["schedule"])


def test_vercel_runtime_lifespan_skips_rehydrate_and_the_background_reaper(monkeypatch, tmp_path):
    calls: list[str] = []
    orchestrator = Orchestrator(store=RunStore(tmp_path))
    monkeypatch.setattr(orchestrator, "rehydrate", lambda **_: calls.append("rehydrate") or [])
    monkeypatch.setenv("RAPHAEL_RUNTIME", "vercel")
    with TestClient(create_app(orchestrator)):
        pass
    assert calls == []
    monkeypatch.delenv("RAPHAEL_RUNTIME")
    with TestClient(create_app(orchestrator)):
        pass
    assert calls == ["rehydrate"]


def _tenant_client(monkeypatch, tmp_path, now):
    monkeypatch.setenv("RAPHAEL_DISPATCH_TOKENS", json.dumps({
        "producer": {"tenant_id": "t", "role": "producer"},
        "connector-1": {"tenant_id": "t", "role": "connector"},
        "connector-2": {"tenant_id": "t", "role": "connector"},
    }))
    monkeypatch.delenv("RAPHAEL_ALLOW_INSECURE_LOCAL", raising=False)
    orchestrator = Orchestrator(store=RunStore(tmp_path), clock=lambda: now[0])
    client = TestClient(create_app(orchestrator))  # no lifespan: no background reaper
    job = job_envelope(lease_ttl_seconds=30)
    assert client.post("/v1/tenants/t/jobs", headers={"Authorization": "Bearer producer"}, json=job).status_code == 202
    claimed = client.get("/v1/tenants/t/jobs/next", headers={"Authorization": "Bearer connector-1"}).json()
    assert claimed["pending"] is True
    now[0] += timedelta(seconds=31)
    return client, orchestrator, job["payload"]["job_id"]


def test_vercel_runtime_reaps_expired_leases_on_connector_requests(monkeypatch, tmp_path):
    now = [datetime.now(timezone.utc)]
    monkeypatch.setenv("RAPHAEL_RUNTIME", "vercel")
    client, orchestrator, job_id = _tenant_client(monkeypatch, tmp_path, now)
    reaped: list[int] = []
    original = orchestrator.reap_expired
    monkeypatch.setattr(orchestrator, "reap_expired", lambda **kw: reaped.append(1) or original(**kw))
    assert client.get("/v1/tenants/t/jobs/next", headers={"Authorization": "Bearer connector-2"}).json() == {
        "messages": [], "pending": False}
    assert reaped == [1]
    stored = orchestrator.store.get_run(job_id)
    assert stored["status"] == "failed_closed" and stored["terminal_reason"] == "job_lease_expired"


def test_default_runtime_leaves_reaping_to_the_background_loop(monkeypatch, tmp_path):
    now = [datetime.now(timezone.utc)]
    monkeypatch.delenv("RAPHAEL_RUNTIME", raising=False)
    client, orchestrator, job_id = _tenant_client(monkeypatch, tmp_path, now)
    reaped: list[int] = []
    monkeypatch.setattr(orchestrator, "reap_expired", lambda **kw: reaped.append(1) or [])
    client.get("/v1/tenants/t/jobs/next", headers={"Authorization": "Bearer connector-2"})
    assert reaped == []


def test_unauthenticated_requests_do_not_trigger_reaping(monkeypatch, tmp_path):
    now = [datetime.now(timezone.utc)]
    monkeypatch.setenv("RAPHAEL_RUNTIME", "vercel")
    client, orchestrator, _ = _tenant_client(monkeypatch, tmp_path, now)
    reaped: list[int] = []
    monkeypatch.setattr(orchestrator, "reap_expired", lambda **kw: reaped.append(1) or [])
    assert client.get("/v1/tenants/t/jobs/next").status_code == 401
    assert reaped == []
    assert dispatch_app_module.vercel_runtime() is True
