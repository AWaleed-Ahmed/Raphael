"""Two-workspace tests verifying GitHub commands, labels, check runs, ingest, and guardrails use per-installation tokens."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "e2e"))
from fake_github import FakeGitHub  # noqa: E402

from raphael_agent.github_commands.auto_comments import maybe_emit_terminal_comment  # noqa: E402
from raphael_agent.github_commands.check_runs import (  # noqa: E402
    maybe_complete_check_run,
    maybe_start_check_run,
)
from raphael_agent.github_commands.handler import handle_issue_comment_event  # noqa: E402
from raphael_agent.github_commands.labels import apply_terminal_labels  # noqa: E402
from raphael_agent.github_commands.sticky import upsert_sticky_footer  # noqa: E402
from raphael_agent.guardrails import go_nogo_checks, live_publish_allowed  # noqa: E402
from raphael_agent.access import InterfacePrincipal  # noqa: E402
from raphael_agent.identity import IdentityStore  # noqa: E402
from raphael_agent.ingest.github import _resolve_default_branch_sha, github_scope  # noqa: E402
from raphael_agent.publish.config import (  # noqa: E402
    github_token_for_installation,
    has_live_github_auth,
    publisher_for_run,
)
from raphael_agent.store import open_run_store  # noqa: E402


@pytest.fixture()
def env_with_fake_gh(tmp_path, monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    fake = FakeGitHub(
        key.public_key(),
        "777",
        "11",
        "acme/api",
        extra_installations={"22": "beta/web"},
    )
    for name in (
        "RAPHAEL_GITHUB_TOKEN",
        "GITHUB_TOKEN",
        "RAPHAEL_GITHUB_INSTALLATION_ID",
        "RAPHAEL_AUTH_SOURCE",
        "RAPHAEL_IDENTITY_DB",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("RAPHAEL_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("RAPHAEL_GITHUB_APP_ID", "777")
    monkeypatch.setenv("RAPHAEL_GITHUB_APP_PRIVATE_KEY", pem)
    monkeypatch.setenv("RAPHAEL_GITHUB_API_BASE", fake.url)
    monkeypatch.setenv("RAPHAEL_PARTNER_MODE", "allowlist")
    monkeypatch.setenv("RAPHAEL_PUBLISH_MODE", "live")
    monkeypatch.setenv("RAPHAEL_LIVE_PUBLISH_FAILURE_CLASSES", "probe_misconfiguration")
    monkeypatch.setenv("RAPHAEL_GITHUB_COMMANDS_ENABLED", "1")
    monkeypatch.setenv("RAPHAEL_GITHUB_AUTO_COMMENTS", "1")
    monkeypatch.setenv("RAPHAEL_GITHUB_CHECK_RUNS", "1")

    store = IdentityStore()
    store.upsert_tenant(
        "t-acme",
        installation_id=11,
        github_account_id=1,
        github_login="acme",
        account_type="Organization",
    )
    store.upsert_tenant(
        "t-beta",
        installation_id=22,
        github_account_id=2,
        github_login="beta",
        account_type="Organization",
    )
    store.upsert_tenant(
        "t-none",
        installation_id=None,
        github_account_id=3,
        github_login="none",
        account_type="User",
    )
    yield fake, tmp_path
    fake.close()


def _make_run(tenant_id: str, owner: str, repo: str, number: int = 1) -> dict:
    return {
        "run_id": f"run-{tenant_id}",
        "tenant_id": tenant_id,
        "status": "success_draft_pr_ready",
        "repository": {"owner": owner, "name": repo},
        "pull_request_number": number,
        "commit_sha": "a" * 40,
        "audit_events": [],
    }


def _tokens_exchanged(fake: FakeGitHub) -> list[str]:
    return [r["path"] for r in fake.requests if r["path"].endswith("/access_tokens")]


def test_labels_sticky_comments_check_runs_and_ingest_use_own_installation(
    env_with_fake_gh, monkeypatch
):
    fake, _tmp = env_with_fake_gh
    run_store = open_run_store()

    run_acme = _make_run("t-acme", "acme", "api", 10)
    run_beta = _make_run("t-beta", "beta", "web", 20)
    run_store.save_run(run_acme)
    run_store.save_run(run_beta)

    # 1. End-to-end labels & default-branch SHA lookup against FakeGitHub.
    assert apply_terminal_labels(run_acme, target=("acme", "api", 10))["posted"] is True
    assert apply_terminal_labels(run_beta, target=("beta", "web", 20))["posted"] is True
    sha_a = _resolve_default_branch_sha("acme", "api", "main", tenant_id="t-acme")
    sha_b = _resolve_default_branch_sha("beta", "web", "main", tenant_id="t-beta")
    assert sha_a and sha_b

    exchanged = set(_tokens_exchanged(fake))
    assert "/app/installations/11/access_tokens" in exchanged
    assert "/app/installations/22/access_tokens" in exchanged

    # 2. Verify every GitHubPublisher call receives its own workspace token.
    recorded: list[tuple[str, str, str]] = []

    class _SpyPublisher:
        def __init__(self, *, token: str | None = None):
            self.token = token

        def list_issue_comments(self, owner, repo, *, issue_number):
            recorded.append(("list_comments", f"{owner}/{repo}", self.token or ""))
            return []

        def create_issue_comment(self, owner, repo, *, issue_number, body):
            recorded.append(("create_comment", f"{owner}/{repo}", self.token or ""))
            return {"id": 1, "body": body}

        def update_issue_comment(self, owner, repo, *, comment_id, body):
            recorded.append(("update_comment", f"{owner}/{repo}", self.token or ""))
            return {"id": comment_id, "body": body}

        def add_issue_labels(self, owner, repo, *, issue_number, labels):
            recorded.append(("add_labels", f"{owner}/{repo}", self.token or ""))

        def create_check_run(self, owner, repo, **kwargs):
            recorded.append(("create_check_run", f"{owner}/{repo}", self.token or ""))
            return {"id": 77}

    monkeypatch.setattr(
        "raphael_agent.publish.config.github_token_for_run",
        lambda run: f"tok-{run.get('tenant_id')}",
    )
    monkeypatch.setattr(
        "raphael_agent.publish.github_client.GitHubPublisher",
        _SpyPublisher,
    )

    assert upsert_sticky_footer(run_acme, target=("acme", "api", 10))["action"] == "create"
    assert upsert_sticky_footer(run_beta, target=("beta", "web", 20))["action"] == "create"
    assert maybe_emit_terminal_comment(run_acme, store=run_store)["comment_posted"] is True
    assert maybe_emit_terminal_comment(run_beta, store=run_store)["comment_posted"] is True
    assert maybe_start_check_run(run_acme, store=run_store)["decision"] == "created"
    assert maybe_start_check_run(run_beta, store=run_store)["decision"] == "created"

    payload_a = {
        "action": "created",
        "installation": {"id": 11},
        "repository": {"name": "api", "owner": {"login": "acme"}},
        "issue": {"number": 10},
        "comment": {
            "id": 101,
            "body": "/raphael status",
            "user": {"login": "alice"},
            "author_association": "MEMBER",
        },
        "sender": {"login": "alice"},
    }
    scope_a = InterfacePrincipal("t-acme", "producer", ("acme/api",))
    handle_issue_comment_event(payload_a, delivery_id="d1", store=run_store, scope=scope_a)

    payload_b = {
        "action": "created",
        "installation": {"id": 22},
        "repository": {"name": "web", "owner": {"login": "beta"}},
        "issue": {"number": 20},
        "comment": {
            "id": 202,
            "body": "/raphael status",
            "user": {"login": "bob"},
            "author_association": "MEMBER",
        },
        "sender": {"login": "bob"},
    }
    scope_b = InterfacePrincipal("t-beta", "producer", ("beta/web",))
    handle_issue_comment_event(payload_b, delivery_id="d2", store=run_store, scope=scope_b)

    acme_tokens = {tok for _op, repo, tok in recorded if repo == "acme/api"}
    beta_tokens = {tok for _op, repo, tok in recorded if repo == "beta/web"}
    assert acme_tokens == {"tok-t-acme"}
    assert beta_tokens == {"tok-t-beta"}
    assert {op for op, _repo, _tok in recorded} >= {
        "list_comments",
        "create_comment",
        "create_check_run",
    }


def test_known_tenant_without_installation_makes_zero_github_calls(env_with_fake_gh, monkeypatch):
    fake, _tmp = env_with_fake_gh
    monkeypatch.setenv("RAPHAEL_GITHUB_INSTALLATION_ID", "11")
    run_store = open_run_store()
    run_none = _make_run("t-none", "acme", "api", 99)
    run_store.save_run(run_none)

    assert publisher_for_run(run_none) is None
    assert live_publish_allowed(run_none) is False
    assert apply_terminal_labels(run_none, target=("acme", "api", 99))["posted"] is False
    assert maybe_emit_terminal_comment(run_none, store=run_store)["comment_posted"] is False
    assert upsert_sticky_footer(run_none, target=("acme", "api", 99))["decision"] == "skipped"
    assert maybe_start_check_run(run_none, store=run_store)["decision"] == "skipped"
    assert maybe_complete_check_run(run_none, store=run_store)["decision"] == "skipped"
    assert _resolve_default_branch_sha("acme", "api", "main", tenant_id="t-none") is None

    res = handle_issue_comment_event(
        {
            "action": "created",
            "installation": {"id": 11},
            "repository": {"name": "api", "owner": {"login": "acme"}},
            "issue": {"number": 99},
            "comment": {
                "id": 999,
                "body": "/raphael status",
                "user": {"login": "alice"},
                "author_association": "MEMBER",
            },
            "sender": {"login": "alice"},
        },
        delivery_id="d-none",
        store=run_store,
        scope=InterfacePrincipal("t-none", "producer", ("acme/api",)),
    )
    assert res["decision"] != "ignored"
    assert _tokens_exchanged(fake) == []


def test_rejects_non_positive_or_bool_and_non_dict_installation(env_with_fake_gh, monkeypatch):
    fake, _tmp = env_with_fake_gh
    monkeypatch.setenv("RAPHAEL_GITHUB_INSTALLATION_ID", "11")
    assert github_token_for_installation(0) is None
    assert github_token_for_installation(-5) is None
    assert github_token_for_installation(False) is None
    assert github_token_for_installation(True) is None
    assert _tokens_exchanged(fake) == []

    monkeypatch.setenv("RAPHAEL_ALLOW_INSECURE_LOCAL", "1")
    assert github_scope({"installation": "bad-value", "repository": {"name": "api", "owner": {"login": "acme"}}}) is None

    run_store = open_run_store()
    res = handle_issue_comment_event(
        {
            "action": "created",
            "installation": "bad-value",
            "repository": {"name": "api", "owner": {"login": "acme"}},
            "issue": {"number": 1},
            "comment": {"id": 1, "body": "hello", "user": {"login": "alice"}},
            "sender": {"login": "alice"},
        },
        delivery_id="d-bad-inst",
        store=run_store,
    )
    assert res["decision"] == "ignored"


def test_sticky_footer_exchanges_token_once(env_with_fake_gh, monkeypatch):
    from raphael_agent.publish.github_client import GitHubPublisher

    fake, _tmp = env_with_fake_gh
    monkeypatch.setattr(GitHubPublisher, "list_issue_comments", lambda self, o, r, *, issue_number: [])
    monkeypatch.setattr(
        GitHubPublisher,
        "create_issue_comment",
        lambda self, o, r, *, issue_number, body: {"id": 1, "body": body},
    )
    run_acme = _make_run("t-acme", "acme", "api", 10)
    res = upsert_sticky_footer(run_acme, target=("acme", "api", 10))
    assert res["posted"] is True
    assert len(_tokens_exchanged(fake)) == 1


def test_guardrails_live_token_present_recognizes_active_installations(env_with_fake_gh):
    _fake, _tmp = env_with_fake_gh
    assert has_live_github_auth() is True
    checks = {c.id: c for c in go_nogo_checks()}
    assert checks["live_token_present"].ok is True


def test_single_global_token_setup_still_works(monkeypatch):
    monkeypatch.setenv("RAPHAEL_GITHUB_TOKEN", "ghp_single_tenant_test")
    assert github_token_for_installation(11) == "ghp_single_tenant_test"
    assert has_live_github_auth() is True
