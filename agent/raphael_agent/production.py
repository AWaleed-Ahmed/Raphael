"""Production-profile readiness and per-tenant webhook credentials.

The production profile is ``RAPHAEL_AUTH_SOURCE=db`` (``identity.db_only()``).
Under it the core must not boot, and ``/health`` must not report ok, while a
required secret is missing or the process would serve plain HTTP.

Per-tenant webhook bearer: Alertmanager, Datadog, CloudWatch and the k8s watcher
cannot sign requests the way GitHub does, so each tenant gets a stateless bearer
``rw_<tenant_id>.<hmac>`` derived from ``RAPHAEL_WEBHOOK_TOKEN_SECRET``. It only
authenticates the four ``/v1/webhooks/*`` ingest routes (never run, connector or
deletion routes), and rotating the secret revokes every token at once.
"""

from __future__ import annotations

import hashlib
import hmac
import os
from typing import Any

from raphael_agent.access import InterfacePrincipal
from raphael_agent.identity import db_only, open_identity_store

WEBHOOK_PREFIX = "rw_"
MIN_SECRET_LENGTH = 16


class ProductionConfigError(RuntimeError):
    """Raised at startup when the production profile is misconfigured."""


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def trusted_tls_front() -> bool:
    """True when a TLS-terminating proxy fronts the process (Vercel always does)."""
    return (
        _env("RAPHAEL_RUNTIME").lower() == "vercel"
        or _env("VERCEL") == "1"
        or _env("RAPHAEL_TRUSTED_TLS_PROXY") == "1"
    )


def tls_files() -> tuple[str, str] | None:
    cert, key = _env("RAPHAEL_TLS_CERT_FILE"), _env("RAPHAEL_TLS_KEY_FILE")
    return (cert, key) if cert and key else None


_UNSAFE_VALUES = (
    ("RAPHAEL_CLIENT_ID", "demo-client"),
    ("RAPHAEL_CLIENT_NAME", "Demo Client"),
    ("RAPHAEL_DEFAULT_REPO_OWNER", "raphael"),
    ("RAPHAEL_AGENT_SANDBOX_MODE", "recorded_stub"),
    ("RAPHAEL_CLUSTER_BACKEND", "mock"),
)


def production_problems(*, listening: bool = False) -> list[str]:
    """Names of what blocks the production profile; empty outside it.

    ``listening`` is true when this process opens its own socket (``main()``), as
    opposed to being imported by a serverless runtime that already sits behind TLS.
    """
    if not db_only():
        return []
    problems: list[str] = []
    if not _env("RAPHAEL_GITHUB_WEBHOOK_SECRET"):
        problems.append("RAPHAEL_GITHUB_WEBHOOK_SECRET is not set")
    secret = _env("RAPHAEL_WEBHOOK_TOKEN_SECRET")
    if not secret:
        problems.append("RAPHAEL_WEBHOOK_TOKEN_SECRET is not set")
    elif len(secret) < MIN_SECRET_LENGTH:
        problems.append(f"RAPHAEL_WEBHOOK_TOKEN_SECRET must be at least {MIN_SECRET_LENGTH} characters")
    uses_database = (
        _env("RAPHAEL_IDENTITY_STORE").lower() == "supabase"
        or _env("RAPHAEL_AGENT_STORE").lower() == "supabase"
        or _env("RAPHAEL_DISPATCH_STATE").lower() == "supabase"
    )
    if uses_database and not _env("RAPHAEL_DATABASE_URL"):
        problems.append("RAPHAEL_DATABASE_URL is not set")
    if os.environ.get("RAPHAEL_ALLOW_INSECURE_LOCAL") == "1":
        problems.append("RAPHAEL_ALLOW_INSECURE_LOCAL must be off in the production profile")
    # Demo and simulation values from .env.example that must never reach production.
    for name, unsafe in _UNSAFE_VALUES:
        if _env(name).lower() == unsafe.lower():
            problems.append(f"{name}={unsafe} is a demo/simulation value and must not be set in the production profile")
    if listening and tls_files() is None and not trusted_tls_front():
        problems.append(
            "refusing to serve plain HTTP: set RAPHAEL_TLS_CERT_FILE and RAPHAEL_TLS_KEY_FILE, "
            "or RAPHAEL_TRUSTED_TLS_PROXY=1 when a TLS-terminating proxy fronts this process"
        )
    return problems


def assert_production_ready(*, listening: bool = False) -> None:
    problems = production_problems(listening=listening)
    if problems:
        raise ProductionConfigError("production profile is not ready: " + "; ".join(problems))


# Per-tenant webhook bearer.


def _mac(tenant_id: str) -> str:
    secret = _env("RAPHAEL_WEBHOOK_TOKEN_SECRET")
    return hmac.new(secret.encode(), f"webhook:{tenant_id}".encode(), hashlib.sha256).hexdigest()


def webhook_tokens_configured() -> bool:
    return len(_env("RAPHAEL_WEBHOOK_TOKEN_SECRET")) >= MIN_SECRET_LENGTH


def webhook_token_for(tenant_id: str) -> str:
    if not webhook_tokens_configured():
        raise ProductionConfigError("RAPHAEL_WEBHOOK_TOKEN_SECRET is not configured")
    return f"{WEBHOOK_PREFIX}{tenant_id}.{_mac(tenant_id)}"


def webhook_principal(bearer: str, store: Any = None) -> InterfacePrincipal | None:
    """The producer principal for a valid, active tenant's webhook bearer, else None."""
    if not bearer.startswith(WEBHOOK_PREFIX) or not webhook_tokens_configured():
        return None
    tenant_id, _, supplied = bearer[len(WEBHOOK_PREFIX):].rpartition(".")
    if not tenant_id or not supplied:
        return None
    if not hmac.compare_digest(supplied.encode(), _mac(tenant_id).encode()):
        return None
    store = store or open_identity_store()
    if store.tenant_status(tenant_id) != "active":
        return None
    repos = store.tenant_repositories(tenant_id)
    if not repos:
        return None
    return InterfacePrincipal(tenant_id, "producer", tuple(repos))
