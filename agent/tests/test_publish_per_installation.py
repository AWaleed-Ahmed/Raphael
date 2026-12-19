"""Publishing uses the run's own tenant installation, against the recording fake GitHub."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "e2e"))
from fake_github import FakeGitHub  # noqa: E402

from raphael_agent.identity import IdentityStore  # noqa: E402
from raphael_agent.publish import publish  # noqa: E402
from tests.test_publish import _base_run  # noqa: E402


@pytest.fixture()
def github(tmp_path, monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    fake = FakeGitHub(key.public_key(), "777", "11", "acme/api", extra_installations={"22": "beta/web"})
    for name in ("RAPHAEL_GITHUB_TOKEN", "GITHUB_TOKEN", "RAPHAEL_GITHUB_INSTALLATION_ID", "RAPHAEL_AUTH_SOURCE",
                 "RAPHAEL_IDENTITY_DB"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("RAPHAEL_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("RAPHAEL_GITHUB_APP_ID", "777")
    monkeypatch.setenv("RAPHAEL_GITHUB_APP_PRIVATE_KEY", pem)
    monkeypatch.setenv("RAPHAEL_GITHUB_API_BASE", fake.url)
    monkeypatch.setenv("RAPHAEL_PARTNER_MODE", "allowlist")
    monkeypatch.setenv("RAPHAEL_PUBLISH_MODE", "live")
    monkeypatch.setenv("RAPHAEL_LIVE_PUBLISH_FAILURE_CLASSES", "probe_misconfiguration")
    yield fake
    fake.close()


def _run(tenant: str, owner: str, name: str) -> dict:
    return _base_run(finalized=True, tenant_id=tenant, run_id=f"run-{tenant}", repository={"owner": owner, "name": name})


def test_two_tenants_publish_through_their_own_installations(github, tmp_path):
    store = IdentityStore()
    store.upsert_tenant("t-acme", installation_id=11, github_account_id=1, github_login="acme", account_type="Organization")
    store.upsert_tenant("t-beta", installation_id=22, github_account_id=2, github_login="beta", account_type="Organization")
    first = publish(_run("t-acme", "acme", "api"))
    second = publish(_run("t-beta", "beta", "web"))
    assert first["ok"] and second["ok"], (first, second)
    assert {p["repo"] for p in github.pulls} == {"acme/api", "beta/web"}
    assert all(p["draft"] for p in github.pulls)
    exchanged = [r["path"] for r in github.requests if r["path"].endswith("/access_tokens")]
    assert exchanged == ["/app/installations/11/access_tokens", "/app/installations/22/access_tokens"]
    assert not [r for r in github.requests if r.get("status") in (401, 404) and not r["path"].endswith("/pulls")
                and "/git/ref/heads/" not in r["path"] and "/contents/" not in r["path"]]


def test_tenant_without_installation_fails_closed(github):
    IdentityStore().upsert_tenant("t-none", installation_id=None, github_account_id=3, github_login="none",
                                  account_type="User")
    result = publish(_run("t-none", "acme", "api"))
    assert result["ok"] is False
    assert result["error"] == "installation_required"
    assert not github.pulls and not github.requests


def test_unknown_tenant_falls_back_to_global_installation(github, monkeypatch):
    monkeypatch.setenv("RAPHAEL_GITHUB_INSTALLATION_ID", "11")
    result = publish(_run("legacy-single-tenant", "acme", "api"))
    assert result["ok"], result
    assert github.requests[0]["path"] == "/app/installations/11/access_tokens"
