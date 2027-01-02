"""Publish configuration (env-driven). Partner dry-run is the pilot default."""

from __future__ import annotations

import os
from typing import Any, Literal

PublishMode = Literal["dry_run", "live"]
PartnerMode = Literal["dry_run", "allowlist", "diagnosis_only"]


def publish_mode() -> PublishMode:
    """Raw RAPHAEL_PUBLISH_MODE (before partner/allowlist gating)."""
    raw = os.environ.get("RAPHAEL_PUBLISH_MODE", "dry_run").strip().lower()
    if raw in {"live", "real", "github"}:
        return "live"
    return "dry_run"


def partner_mode() -> PartnerMode:
    """Pilot partner mode.

    - ``dry_run`` (default): always dry-run publish (safe partner default)
    - ``allowlist``: live draft PR only when ``RAPHAEL_PUBLISH_MODE=live``,
      token present, and failure class is in ``RAPHAEL_LIVE_PUBLISH_FAILURE_CLASSES``
    - ``diagnosis_only``: same as dry_run publish, message marks diagnosis-only partner path
    """
    raw = os.environ.get("RAPHAEL_PARTNER_MODE", "dry_run").strip().lower()
    if raw in {"allowlist", "allow", "pilot_allowlist"}:
        return "allowlist"
    if raw in {"diagnosis_only", "diagnosis", "diagnose_only"}:
        return "diagnosis_only"
    return "dry_run"


def live_publish_failure_classes() -> frozenset[str]:
    """Allowlisted failure classes for live draft PRs. Empty ⇒ no live publishes."""
    raw = os.environ.get("RAPHAEL_LIVE_PUBLISH_FAILURE_CLASSES", "").strip()
    if not raw:
        return frozenset()
    return frozenset(p.strip() for p in raw.split(",") if p.strip())


def failure_class_from_run(run: dict[str, Any]) -> str | None:
    diagnosis = run.get("diagnosis") or {}
    classification = diagnosis.get("classification") or {}
    value = classification.get("failure_class")
    return str(value) if value else None


def deployment_publish_mode() -> PublishMode:
    """What this deployment can do at all: ``live`` only when partner allowlist, live mode and a class allowlist are set."""
    if partner_mode() == "allowlist" and publish_mode() == "live" and live_publish_failure_classes():
        return "live"
    return "dry_run"


def effective_publish_mode(run: dict[str, Any]) -> PublishMode:
    """Resolve dry_run vs live after partner mode + failure-class allowlist."""
    partner = partner_mode()
    if partner in {"dry_run", "diagnosis_only"}:
        return "dry_run"
    # allowlist partner mode
    if publish_mode() != "live":
        return "dry_run"
    allowed = live_publish_failure_classes()
    if not allowed:
        return "dry_run"
    failure_class = failure_class_from_run(run)
    if failure_class and failure_class in allowed:
        return "live"
    return "dry_run"


def github_token() -> str | None:
    """Resolve GitHub auth: PAT env first, else optional App installation token."""
    pat = (
        os.environ.get("RAPHAEL_GITHUB_TOKEN")
        or os.environ.get("GITHUB_TOKEN")
        or None
    )
    if pat:
        return pat
    try:
        from raphael_agent.publish.github_app import (
            app_auth_configured,
            fetch_installation_token,
        )

        if app_auth_configured():
            return fetch_installation_token()
    except Exception:  # noqa: BLE001 — fail closed
        return None
    return None


class InstallationRequired(RuntimeError):
    """A known tenant has no GitHub App installation to publish with."""


def github_token_for_run(run: dict[str, Any]) -> str | None:
    """Token for publishing ``run``: PAT, else the run's own tenant installation.

    A tenant known to the identity store but without an installation fails closed
    (``InstallationRequired``). Only a tenant the store does not know (the legacy
    single-tenant setup) falls back to ``RAPHAEL_GITHUB_INSTALLATION_ID``.
    """
    pat = os.environ.get("RAPHAEL_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN") or None
    if pat:
        return pat
    from raphael_agent.publish.github_app import app_key_configured, fetch_installation_token

    tenant_id = run.get("tenant_id")
    if tenant_id and app_key_configured():
        from raphael_agent.identity import open_identity_store

        known, installation = open_identity_store().tenant_installation(str(tenant_id))
        if known:
            if not installation:
                raise InstallationRequired(
                    f"tenant {tenant_id} has no GitHub App installation; install the Raphael app to publish"
                )
            return fetch_installation_token(installation=installation)
    return github_token()


def parse_positive_installation_id(value: Any) -> int | None:
    """Return a positive integer installation ID, rejecting booleans and non-positive values."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            parsed = int(text)
        except ValueError:
            return None
        return parsed if parsed > 0 else None
    return None


def github_token_for_installation(installation_id: int | str | None) -> str | None:
    """Resolve a GitHub token for a webhook installation without falling back to another tenant."""
    pat = os.environ.get("RAPHAEL_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN") or None
    if pat:
        return pat
    if installation_id is not None:
        inst = parse_positive_installation_id(installation_id)
        if inst is None:
            return None
        try:
            from raphael_agent.publish.github_app import (
                app_key_configured,
                fetch_installation_token,
            )

            if app_key_configured():
                return fetch_installation_token(installation=inst)
        except Exception:  # noqa: BLE001 — fail closed, never leak token or fall back
            return None
        return None
    return github_token()


def token_for_tenant_or_installation(
    *,
    tenant_id: str | None = None,
    installation_id: int | str | None = None,
) -> str | None:
    """Resolve token for a known DB tenant, else verified webhook installation_id, else global."""
    pat = os.environ.get("RAPHAEL_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN") or None
    if pat:
        return pat
    if tenant_id:
        from raphael_agent.publish.github_app import app_key_configured

        if app_key_configured():
            from raphael_agent.identity import open_identity_store

            known, _installation = open_identity_store().tenant_installation(str(tenant_id))
            if known:
                return github_token_for_run({"tenant_id": tenant_id})
    return github_token_for_installation(installation_id)


def publisher_for_run(run: dict[str, Any] | None = None):
    """Build a ``GitHubPublisher`` scoped strictly to ``run``'s tenant installation.

    Returns ``None`` (fail closed, no GitHub call) when a known tenant lacks an
    installation or no token is available.
    """
    token: str | None
    try:
        token = github_token_for_run(run) if run is not None else github_token()
    except InstallationRequired:
        return None
    except Exception:  # noqa: BLE001 — fail closed
        return None
    if not token:
        return None
    try:
        from raphael_agent.publish.github_client import GitHubPublisher

        return GitHubPublisher(token=token)
    except Exception:  # noqa: BLE001 — fail closed
        return None


def has_live_github_auth() -> bool:
    """True when either a global token/installation or an active tenant installation is configured."""
    if github_token():
        return True
    try:
        from raphael_agent.publish.github_app import app_key_configured

        if app_key_configured():
            from raphael_agent.identity import open_identity_store

            return open_identity_store().has_active_installation()
    except Exception:  # noqa: BLE001 — fail closed
        return False
    return False


def github_api_base() -> str:
    return os.environ.get("RAPHAEL_GITHUB_API_BASE", "https://api.github.com").rstrip(
        "/"
    )


def base_branch() -> str:
    return os.environ.get("RAPHAEL_GITHUB_BASE_BRANCH", "main").strip() or "main"


def pr_labels() -> list[str]:
    raw = os.environ.get("RAPHAEL_GITHUB_PR_LABELS", "raphael,agent-generated")
    return [p.strip() for p in raw.split(",") if p.strip()]


def pr_reviewers() -> list[str]:
    """Optional GitHub logins to request as reviewers (best-effort).

    Merges ``RAPHAEL_GITHUB_REVIEWERS`` with CODEOWNERS-derived logins when
    ``RAPHAEL_REVIEWERS_FROM_CODEOWNERS=1`` and a workspace/CODEOWNERS path is set.
    """
    raw = os.environ.get("RAPHAEL_GITHUB_REVIEWERS", "").strip()
    reviewers = [p.strip().lstrip("@") for p in raw.split(",") if p.strip()]
    if os.environ.get("RAPHAEL_REVIEWERS_FROM_CODEOWNERS", "0").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }:
        from raphael_agent.publish.codeowners import reviewers_from_codeowners

        for login in reviewers_from_codeowners():
            if login not in reviewers:
                reviewers.append(login)
    return reviewers


def committer_name() -> str:
    return os.environ.get("RAPHAEL_GIT_COMMITTER_NAME", "raphael-agent")


def committer_email() -> str:
    return os.environ.get(
        "RAPHAEL_GIT_COMMITTER_EMAIL", "raphael-agent@users.noreply.github.com"
    )
