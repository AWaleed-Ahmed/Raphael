"""HTTP entrypoints for GitHub webhooks (Phase 1) + I0 run APIs."""

from __future__ import annotations

import json
import os
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from raphael_agent.http_api.auth import (
    check_interface_auth,
    client_host,
    enforce_transport,
    error_envelope,
    insecure_local,
    source_ip,
    principal,
    scoped_run,
    scope_key,
    bind_ingest_scope,
)
from raphael_agent.identity import IdentityStore, open_identity_store
from raphael_agent.timeutil import utc_now
from raphael_agent.ingest import (
    WebhookAuthError,
    accept_normalized_event,
    parse_github_webhook,
    should_auto_run_graph,
    verify_github_signature,
)
from raphael_agent.ingest.dispatch_bridge import bridge_enabled, submit_to_dispatch
from raphael_agent.ingest.policy import IngestPolicyConfig
from raphael_agent.quotas import RateLimited, enforce
from raphael_agent.runs import RunApiError, apply_run_action, create_run, list_runs
from raphael_agent.store import open_run_store


def _store():
    return open_run_store()


def _try_dispatch_bridge(seed: dict[str, Any], run: dict[str, Any] | None) -> bool:
    """Attempt to bridge an accepted event to dispatch.

    Returns True if the bridge successfully submitted a job to dispatch
    (caller should NOT also run the stub graph for this event). Returns
    False if the bridge is disabled, skipped, or failed (caller should
    proceed with whatever existing behavior it would have used).

    Never raises — all errors are caught and returned as False so a
    bridge failure never crashes or blocks the webhook response.
    """
    if not bridge_enabled() or run is None:
        return False
    try:
        result = submit_to_dispatch(seed, run)
        if result.get("submitted", False):
            _store().save_run(dict(run))
            return True
        return False
    except Exception:  # noqa: BLE001
        return False


def _ignored_trigger_kind(event_name: str) -> str:
    return {
        "workflow_run": "github_workflow_run",
        "check_run": "github_check_run",
        "deployment_status": "github_deployment_status",
        "issues": "github_issue",
    }.get(event_name, "manual")


def rate_limited_response(exc: RateLimited) -> JSONResponse:
    response = error_envelope(exc.code, exc.message, status=429, retryable=True)
    response.headers["Retry-After"] = str(exc.retry_after)
    return response


def guarded(handler):
    """Map ``RateLimited`` raised anywhere in a handler to 429 with ``Retry-After``."""
    import functools

    @functools.wraps(handler)
    async def wrapper(request: Request) -> JSONResponse:
        try:
            return await handler(request)
        except RateLimited as exc:
            return rate_limited_response(exc)

    return wrapper


def _intake_auth(request: Request) -> JSONResponse | None:
    """Shared front door of the non-GitHub ingest webhooks: IP limit, credentials, tenant limit."""
    enforce("webhook_ip", source_ip(request))
    denied = check_interface_auth(request, "producer", webhook=True)
    if denied is not None:
        return denied
    identity = principal(request)
    if identity is not None:
        enforce("webhook_tenant", identity.tenant_id)
    return None


async def health(_: Request) -> JSONResponse:
    from raphael_agent.production import production_problems

    problems = production_problems()
    if problems:
        # Fail loudly: a production profile with a missing secret is not healthy.
        return JSONResponse(
            {"ok": False, "service": "raphael-agent", "problems": problems}, status_code=503
        )
    body = {"ok": True, "service": "raphael-agent", "phase": "phase6-dual-path"}
    # In the combined core (run.py, api/index.py) this route shadows dispatch's /health,
    # and Ignis reads contracts_version from it for its contract handshake.
    try:
        from raphael_dispatch.protocol import get_schemas
    except ImportError:
        pass
    else:
        body["contracts_version"] = get_schemas().version
    return JSONResponse(body)


async def metrics(request: Request) -> JSONResponse:
    from raphael_agent.metrics import summarize_store

    denied = check_interface_auth(request)
    if denied is not None:
        return denied
    identity = principal(request)
    return JSONResponse(
        summarize_store(_store(), run_filter=identity.allows if identity else None)
    )


async def go_nogo(request: Request) -> JSONResponse:
    from raphael_agent.guardrails import go_nogo_verdict

    denied = check_interface_auth(request, "operator")
    if denied is not None:
        return denied
    verdict = go_nogo_verdict()
    return JSONResponse(verdict, status_code=200 if verdict["go"] else 409)


async def post_feedback(request: Request) -> JSONResponse:
    from raphael_agent.feedback import default_feedback_recorder, normalize_feedback_event

    denied = check_interface_auth(request, "producer")
    if denied is not None:
        return denied
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        return JSONResponse({"error": "invalid_json"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "body_must_be_object"}, status_code=400)
    try:
        body = dict(body)
        identity = principal(request)
        if identity is not None:
            run = _store().get_run(str(body.get("run_id") or ""))
            if not scoped_run(request, run):
                return error_envelope("not_found", "run not found", status=404)
            from raphael_agent.feedback import feedback_from_run

            body = feedback_from_run(
                run,
                outcome=str(body.get("outcome") or "other"),
                source="http",
                notes=body.get("notes"),
                actor=f"{identity.role}:{identity.tenant_id}",
            )
        body.setdefault("source", "http")
        event = normalize_feedback_event(body)
        recorded = default_feedback_recorder().record(event)
    except ValueError as exc:
        return JSONResponse({"error": "invalid_feedback", "message": str(exc)}, status_code=400)
    return JSONResponse(recorded, status_code=201)


async def list_runs_http(request: Request) -> JSONResponse:
    denied = check_interface_auth(request)
    if denied is not None:
        return denied
    qp = request.query_params

    def _opt_int(name: str) -> int | None:
        raw = qp.get(name)
        if raw is None or raw == "":
            return None
        try:
            return int(raw)
        except ValueError as exc:
            raise RunApiError("invalid_request", f"invalid {name}") from exc

    try:
        limit_raw = qp.get("limit") or "20"
        limit = int(limit_raw)
        payload = list_runs(
            _store(),
            owner=qp.get("owner") or None,
            repo=qp.get("repo") or None,
            q=qp.get("q") or None,
            status=qp.get("status") or None,
            issue_number=_opt_int("issue_number"),
            pull_request_number=_opt_int("pull_request_number"),
            limit=limit,
            cursor=qp.get("cursor") or None,
            run_filter=principal(request).allows if principal(request) else None,
        )
    except RunApiError as exc:
        return error_envelope(exc.code, exc.message, status=exc.status)
    except Exception as exc:  # noqa: BLE001
        return error_envelope("invalid_request", str(exc), status=400)
    return JSONResponse(payload)


@guarded
async def create_run_http(request: Request) -> JSONResponse:
    denied = check_interface_auth(request, "producer")
    if denied is not None:
        return denied
    if principal(request) is not None:
        enforce("runs_create", principal(request).tenant_id)
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        return error_envelope("invalid_request", "invalid_json", status=400)
    if not isinstance(body, dict):
        return error_envelope("invalid_request", "body_must_be_object", status=400)
    try:
        identity = principal(request)
        if identity is not None:
            if any(
                key in body and body[key] != value
                for key, value in identity.ownership.items()
            ):
                return error_envelope(
                    "forbidden", "ownership does not match credentials", status=403
                )
            if not identity.allows(
                {**identity.ownership, "repository": body.get("repository")}
            ):
                return error_envelope(
                    "forbidden", "repository is not permitted", status=403
                )
            if body.get("workspace_path") and not insecure_local(request):
                return error_envelope(
                    "forbidden", "server workspace paths are not accepted", status=403
                )
            repo = body.get("repository") or {}
            canonical = f"https://github.com/{repo.get('owner')}/{repo.get('name')}.git"
            if repo.get("clone_url") and repo["clone_url"] != canonical:
                return error_envelope(
                    "forbidden", "repository clone URL is not permitted", status=403
                )
            body["actor"] = f"{identity.role}:{identity.tenant_id}"
        result = create_run(
            body,
            store=_store(),
            scope=scope_key(request),
            ownership=identity.ownership if identity else None,
        )
    except RunApiError as exc:
        return error_envelope(exc.code, exc.message, status=exc.status)
    except RateLimited:
        raise
    except Exception as exc:  # noqa: BLE001
        return error_envelope("invalid_request", str(exc), status=400)
    status = 200 if result.get("idempotent_replay") else 201
    return JSONResponse(result, status_code=status)


@guarded
async def run_action_http(request: Request) -> JSONResponse:
    denied = check_interface_auth(request, "operator")
    if denied is not None:
        return denied
    run_id = request.path_params["run_id"]
    if principal(request) is not None:
        enforce("run_action", principal(request).tenant_id)
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        return error_envelope("invalid_request", "invalid_json", status=400)
    if not isinstance(body, dict):
        return error_envelope("invalid_request", "body_must_be_object", status=400)
    try:
        if not scoped_run(request, _store().get_run(run_id)):
            return error_envelope("not_found", "run not found", status=404)
        if principal(request):
            body["actor"] = f"{principal(request).role}:{principal(request).tenant_id}"
        result = apply_run_action(
            run_id, body, store=_store(), scope=scope_key(request)
        )
    except RunApiError as exc:
        return error_envelope(exc.code, exc.message, status=exc.status)
    except RateLimited:
        raise
    except Exception as exc:  # noqa: BLE001
        return error_envelope("invalid_request", str(exc), status=400)
    return JSONResponse(result, status_code=200)


AUTH_RATE_LIMIT = 60  # requests per source per minute; the Vercel proxy shares source IPs
_auth_hits: dict[str, list[float]] = {}


def _auth_rate_limited(request: Request) -> bool:
    import time

    now, source = time.monotonic(), client_host(request)
    recent = [hit for hit in _auth_hits.get(source, []) if now - hit < 60]
    recent.append(now)
    _auth_hits[source] = recent
    return len(recent) > AUTH_RATE_LIMIT


def _session_bearer(request: Request) -> str | None:
    from raphael_agent.http_api.auth import bearer_from_request
    from raphael_agent.identity import SESSION_PREFIX

    token = bearer_from_request(request)
    return token if token.startswith(SESSION_PREFIX) else None


async def github_login_start(request: Request) -> JSONResponse:
    from raphael_agent.github_oauth import authorize_url, oauth_configured

    if _auth_rate_limited(request):
        return error_envelope("rate_limited", "too many login attempts", status=429, retryable=True)
    if not oauth_configured():
        return error_envelope("unavailable", "GitHub login is not configured", status=503)
    state = open_identity_store().create_oauth_state()
    return JSONResponse(
        {"authorize_url": authorize_url(state), "state": state}, headers={"Cache-Control": "no-store"}
    )


async def github_login_callback(request: Request) -> JSONResponse:
    import httpx

    from raphael_agent.github_oauth import OAuthError, access_for_user, exchange_code, fetch_user, oauth_configured

    if _auth_rate_limited(request):
        return error_envelope("rate_limited", "too many login attempts", status=429, retryable=True)
    if not oauth_configured():
        return error_envelope("unavailable", "GitHub login is not configured", status=503)
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        body = None
    code = body.get("code") if isinstance(body, dict) else None
    state = body.get("state") if isinstance(body, dict) else None
    store = open_identity_store()
    if not isinstance(code, str) or not isinstance(state, str) or not store.consume_oauth_state(state):
        return error_envelope("invalid_request", "login failed", status=400)
    try:
        user_token = exchange_code(code)
        user_id, login = fetch_user(user_token)
        access = access_for_user(user_token, user_id, store)
    except (OAuthError, httpx.HTTPError, ValueError):
        return error_envelope("upstream_error", "login failed", status=502, retryable=True)
    session = store.create_session(user_id, login, access)
    return JSONResponse(
        {"session_token": session, **store.session_info(session)}, headers={"Cache-Control": "no-store"}
    )


async def logout_http(request: Request) -> JSONResponse:
    token = _session_bearer(request)
    if token is None:
        return error_envelope("unauthorized", "a session is required", status=401)
    open_identity_store().revoke_session(token)
    return JSONResponse({"logged_out": True})


async def me_http(request: Request) -> JSONResponse:
    token = _session_bearer(request)
    info = open_identity_store().session_info(token) if token else None
    if info is None:
        return error_envelope("unauthorized", "invalid or expired session", status=401)
    from raphael_agent.publish.config import deployment_publish_mode

    # publish_mode is deployment-wide (what Raphael can do here), the same for every role.
    return JSONResponse({**info, "publish_mode": deployment_publish_mode()}, headers={"Cache-Control": "no-store"})


async def installation_repositories_http(request: Request) -> JSONResponse:
    """Repositories the current tenant selected on its GitHub App installation (read-only, any role)."""
    tenant, denied = _connector_tenant(request, None)
    if denied is not None:
        return denied
    store = open_identity_store()
    _, installation = store.tenant_installation(tenant)
    return JSONResponse(
        {
            "installation_id": installation,
            "repositories": [{"full_name": name} for name in store.tenant_repositories(tenant)],
            "source": "stored",
        },
        headers={"Cache-Control": "no-store"},
    )


MAX_ACTIVE_CONNECTORS = 10


def _connector_tenant(request: Request, role: str | None) -> tuple[str | None, JSONResponse | None]:
    denied = check_interface_auth(request, role)
    if denied is not None:
        return None, denied
    identity = principal(request)
    if identity is None:
        return None, error_envelope("forbidden", "a tenant identity is required", status=403)
    return identity.tenant_id, None


def _core_contracts_version() -> str | None:
    try:
        from raphael_dispatch.protocol import get_schemas
    except ImportError:
        pass
    else:
        version = get_schemas().version
        if version and version != "unknown":
            return version
    version_path = Path(__file__).resolve().parents[3] / "CONTRACTS_VERSION"
    if version_path.is_file():
        return version_path.read_text(encoding="utf-8").strip() or None
    return None


async def list_connectors_http(request: Request) -> JSONResponse:
    from raphael_agent.identity import contracts_compatible

    tenant, denied = _connector_tenant(request, None)
    if denied is not None:
        return denied
    core_contracts = _core_contracts_version()
    connectors = []
    for row in open_identity_store().list_connectors(tenant):
        item = dict(row)
        item["contracts_compatible"] = contracts_compatible(
            item.get("contracts_version"), core_contracts
        )
        item["core_contracts_version"] = core_contracts
        connectors.append(item)
    return JSONResponse({"connectors": connectors})


@guarded
async def create_connector_http(request: Request) -> JSONResponse:
    tenant, denied = _connector_tenant(request, "operator")
    if denied is not None:
        return denied
    enforce("connector_create", tenant)
    try:
        body = await request.json() if await request.body() else {}
    except Exception:  # noqa: BLE001
        return error_envelope("invalid_request", "invalid_json", status=400)
    label = body.get("label", "") if isinstance(body, dict) else None
    if not isinstance(label, str) or len(label.strip()) > 64:
        return error_envelope("invalid_request", "label must be a string of at most 64 characters", status=400)
    store = open_identity_store()
    if store.tenant_status(tenant) != "active":
        return error_envelope("conflict", "tenant is not an active GitHub App installation", status=409)
    active = [row for row in store.list_connectors(tenant) if row["revoked_at"] is None]
    if len(active) >= MAX_ACTIVE_CONNECTORS:
        return error_envelope("conflict", "active connector limit reached; revoke one first", status=409)
    connector_id, token = store.create_connector(tenant, label=label.strip())
    # The raw token is returned exactly once; only its hash is stored.
    return JSONResponse(
        {"connector_id": connector_id, "tenant_id": tenant, "label": label.strip(), "token": token},
        status_code=201,
        headers={"Cache-Control": "no-store"},
    )


async def revoke_connector_http(request: Request) -> JSONResponse:
    tenant, denied = _connector_tenant(request, "operator")
    if denied is not None:
        return denied
    connector_id = request.path_params["connector_id"]
    if not open_identity_store().revoke_connector(tenant, connector_id):
        return error_envelope("not_found", "connector not found", status=404)
    return JSONResponse({"connector_id": connector_id, "revoked": True})


@guarded
async def delete_tenant_http(request: Request) -> JSONResponse:
    """Operator-initiated erasure of the signed-in tenant's data (runs, evidence, feedback, connectors, sessions)."""
    import asyncio

    from raphael_agent.tenant_data import delete_tenant_data

    tenant, denied = _connector_tenant(request, "operator")
    if denied is not None:
        return denied
    enforce("tenant_delete", tenant)
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        body = None
    if not isinstance(body, dict) or body.get("confirm") != tenant:
        return error_envelope(
            "invalid_request", "send {\"confirm\": \"<tenant_id>\"} to confirm deletion", status=400
        )
    counts = await asyncio.to_thread(delete_tenant_data, tenant, store=_store())
    return JSONResponse(
        {"tenant_id": tenant, "deleted": True, "counts": counts}, headers={"Cache-Control": "no-store"}
    )


async def webhook_token_http(request: Request) -> JSONResponse:
    """The tenant's bearer for the Alertmanager, Datadog, CloudWatch and k8s webhooks."""
    from raphael_agent.production import webhook_token_for, webhook_tokens_configured

    tenant, denied = _connector_tenant(request, "operator")
    if denied is not None:
        return denied
    if not webhook_tokens_configured():
        return error_envelope("unavailable", "webhook tokens are not configured", status=503)
    return JSONResponse(
        {"tenant_id": tenant, "token": webhook_token_for(tenant)}, headers={"Cache-Control": "no-store"}
    )


@guarded
async def github_webhook(request: Request) -> JSONResponse:
    body = await request.body()
    event_name = request.headers.get("x-github-event", "")
    delivery_id = request.headers.get("x-github-delivery")
    signature = request.headers.get("x-hub-signature-256")
    from raphael_agent.identity import db_only
    from raphael_agent.ingest.github import github_scope, webhook_secret

    insecure_transport = enforce_transport(request)
    if insecure_transport is not None:
        return insecure_transport
    enforce("webhook_ip", source_ip(request))
    from raphael_agent.ingest.installations import INSTALLATION_EVENTS, handle_installation_event

    try:
        if not webhook_secret() and (db_only() or not insecure_local(request)):
            raise WebhookAuthError("GitHub webhook secret is not configured")
        verify_github_signature(body, signature)
        payload = json.loads(body)
        if not isinstance(payload, dict):
            raise ValueError("webhook JSON must be an object")
        if event_name in INSTALLATION_EVENTS:
            # Lifecycle events carry no repository, so they bypass repo scoping.
            return JSONResponse(handle_installation_event(event_name, payload), status_code=202)
        identity = github_scope(payload)
        if identity is not None:
            enforce("webhook_tenant", identity.tenant_id)
        if identity is not None and delivery_id:
            delivery_id = f"{identity.namespace}:{delivery_id}"
    except WebhookAuthError as exc:
        return error_envelope("unauthorized", str(exc), status=401)
    except (ValueError, UnicodeDecodeError):
        return error_envelope("invalid_request", "invalid webhook JSON", status=400)

    if event_name == "issue_comment":
        from raphael_agent.github_commands import (
            github_commands_enabled,
            handle_issue_comment_event,
        )

        try:
            verify_github_signature(body, signature)
        except WebhookAuthError as exc:
            return JSONResponse(
                {"error": "unauthorized", "message": str(exc)}, status_code=401
            )
        if not github_commands_enabled():
            return JSONResponse(
                {
                    "decision": "ignored",
                    "reason": "RAPHAEL_GITHUB_COMMANDS is off (set to 1 to enable)",
                    "event": "issue_comment",
                },
                status_code=202,
            )
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            return JSONResponse({"error": "invalid", "message": str(exc)}, status_code=400)
        if not isinstance(payload, dict):
            return JSONResponse(
                {"error": "invalid", "message": "webhook JSON must be an object"},
                status_code=400,
            )
        result = handle_issue_comment_event(
            payload, delivery_id=delivery_id, store=_store(), scope=identity
        )
        return JSONResponse(result, status_code=202)

    if event_name == "pull_request":
        from raphael_agent.feedback import (
            default_feedback_recorder,
            feedback_from_pull_request_webhook,
        )

        try:
            verify_github_signature(body, signature)
            payload = json.loads(body.decode("utf-8"))
        except WebhookAuthError as exc:
            return JSONResponse({"error": "unauthorized", "message": str(exc)}, status_code=401)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            return JSONResponse({"error": "invalid", "message": str(exc)}, status_code=400)
        event = feedback_from_pull_request_webhook(payload if isinstance(payload, dict) else {})
        if event is None:
            return JSONResponse(
                {"decision": "ignored", "reason": "pull_request action not mapped"},
                status_code=202,
            )
        event["raw_ref"] = _store().save_raw_event(
            delivery_id or event["event_id"], payload
        )
        recorded = default_feedback_recorder().record(event)
        return JSONResponse({"feedback": recorded}, status_code=202)

    try:
        seed, ignore_reason = parse_github_webhook(
            body,
            event_name=event_name,
            delivery_id=delivery_id,
            signature_header=signature,
        )
    except WebhookAuthError as exc:
        decision = {
            "decision": "unauthorized",
            "event_id": delivery_id or "unknown",
            "fingerprint": "unauthorized",
            "decided_at": utc_now(),
            "reason": str(exc),
        }
        _store().append_decision(decision)
        return JSONResponse(decision, status_code=401)
    except ValueError as exc:
        return JSONResponse(
            {
                "decision": "invalid",
                "event_id": delivery_id or "unknown",
                "fingerprint": "invalid",
                "decided_at": utc_now(),
                "reason": str(exc),
            },
            status_code=400,
        )

    if seed is None:
        decision = {
            "decision": "ignored",
            "event_id": delivery_id or f"{event_name}:ignored",
            "fingerprint": f"ignored|{event_name}",
            "decided_at": utc_now(),
            "reason": ignore_reason or "event ignored",
            "trigger_kind": _ignored_trigger_kind(event_name),
        }
        _store().append_decision(decision)
        return JSONResponse(decision, status_code=202)

    try:
        payload_obj: dict[str, Any] = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        payload_obj = {"raw": "unparsed"}

    sandbox_mode = os.environ.get("RAPHAEL_AGENT_SANDBOX_MODE", "skipped")
    store = _store()

    if should_auto_run_graph():
        mode = sandbox_mode if sandbox_mode != "skipped" else "recorded_stub"
        decision, run = accept_normalized_event(
            seed,
            store=store,
            policy=IngestPolicyConfig.from_env(),
            raw_payload=payload_obj,
            sandbox_mode=mode,
        )
        if run is not None:
            # Precedence: if bridge is enabled and submits successfully,
            # dispatch owns execution for this event — do NOT also run
            # the stub graph. Fall back to stub graph only if bridge
            # is disabled, skipped, or failed.
            if _try_dispatch_bridge(seed, run):
                store.save_run(dict(run))
                return JSONResponse(
                    {
                        "ingest": decision,
                        "run_id": run.get("run_id"),
                        "dispatch_job_id": run.get("dispatch_job_id"),
                        "status": run.get("status"),
                    }
                )
            from raphael_agent.graph import run_stub_graph

            final = run_stub_graph(run)
            store.save_run(dict(final))
            return JSONResponse(
                {
                    "ingest": decision,
                    "run_id": final.get("run_id"),
                    "status": final.get("status"),
                }
            )
        return JSONResponse({"ingest": decision}, status_code=202)

    decision, run = accept_normalized_event(
        seed,
        store=store,
        policy=IngestPolicyConfig.from_env(),
        raw_payload=payload_obj,
        sandbox_mode=sandbox_mode,
    )
    body_out: dict[str, Any] = {"ingest": decision}
    if run is not None:
        _try_dispatch_bridge(seed, run)
        body_out["run_id"] = run["run_id"]
        body_out["status"] = run["status"]
        if run.get("dispatch_job_id"):
            body_out["dispatch_job_id"] = run["dispatch_job_id"]
    return JSONResponse(body_out, status_code=202)


@guarded
async def k8s_webhook(request: Request) -> JSONResponse:
    """FR-002: accept workload-health failure events (sidecar / file forwarder)."""
    denied = _intake_auth(request)
    if denied is not None:
        return denied

    from raphael_agent.ingest.k8s_watcher import k8s_watcher_enabled, normalize_k8s_workload

    if not k8s_watcher_enabled():
        return JSONResponse(
            {
                "decision": "ignored",
                "reason": "RAPHAEL_K8S_WATCHER is off (set to 1 to enable)",
                "trigger_kind": "k8s_workload",
            },
            status_code=202,
        )
    try:
        payload = await request.json()
    except Exception:  # noqa: BLE001
        return JSONResponse({"error": "invalid_json"}, status_code=400)
    if not isinstance(payload, dict):
        return JSONResponse({"error": "body_must_be_object"}, status_code=400)

    store = _store()
    delivery_id = request.headers.get("x-raphael-delivery") or f"k8s-{utc_now()}"
    try:
        seed = normalize_k8s_workload(
            payload,
            raw_ref=f"k8s:{delivery_id}",
            received_at=utc_now(),
        )
    except ValueError as exc:
        decision = {
            "decision": "ignored",
            "event_id": delivery_id,
            "fingerprint": "ignored|k8s_workload",
            "decided_at": utc_now(),
            "reason": str(exc),
            "trigger_kind": "k8s_workload",
        }
        store.append_decision(decision)
        return JSONResponse(decision, status_code=202)

    denied = bind_ingest_scope(request, seed)
    if denied is not None:
        return denied
    sandbox_mode = os.environ.get("RAPHAEL_AGENT_SANDBOX_MODE", "skipped")
    if should_auto_run_graph():
        mode = sandbox_mode if sandbox_mode != "skipped" else "recorded_stub"
        decision, run = accept_normalized_event(
            seed,
            store=store,
            policy=IngestPolicyConfig.from_env(),
            raw_payload=payload,
            sandbox_mode=mode,
        )
        if run is not None:
            if _try_dispatch_bridge(seed, run):
                store.save_run(dict(run))
                return JSONResponse(
                    {
                        "ingest": decision,
                        "run_id": run.get("run_id"),
                        "dispatch_job_id": run.get("dispatch_job_id"),
                        "status": run.get("status"),
                    }
                )
            from raphael_agent.graph import run_stub_graph

            final = run_stub_graph(run)
            store.save_run(dict(final))
            return JSONResponse(
                {
                    "ingest": decision,
                    "run_id": final.get("run_id"),
                    "status": final.get("status"),
                }
            )
        return JSONResponse({"ingest": decision}, status_code=202)

    decision, run = accept_normalized_event(
        seed,
        store=store,
        policy=IngestPolicyConfig.from_env(),
        raw_payload=payload,
        sandbox_mode=sandbox_mode,
    )
    body_out: dict[str, Any] = {"ingest": decision}
    if run is not None:
        _try_dispatch_bridge(seed, run)
        body_out["run_id"] = run["run_id"]
        body_out["status"] = run["status"]
        if run.get("dispatch_job_id"):
            body_out["dispatch_job_id"] = run["dispatch_job_id"]
    return JSONResponse(body_out, status_code=202)


@guarded
async def alertmanager_webhook(request: Request) -> JSONResponse:
    denied = _intake_auth(request)
    if denied is not None:
        return denied

    from raphael_agent.ingest.apm_webhook import normalize_alertmanager_webhook

    try:
        payload = await request.json()
    except Exception:  # noqa: BLE001
        return JSONResponse({"error": "invalid_json"}, status_code=400)
    if not isinstance(payload, dict):
        return JSONResponse({"error": "payload_must_be_object"}, status_code=400)

    seed = normalize_alertmanager_webhook(payload)
    store = _store()
    denied = bind_ingest_scope(request, seed)
    if denied is not None:
        return denied
    sandbox_mode = os.environ.get("RAPHAEL_AGENT_SANDBOX_MODE", "recorded_stub")

    if should_auto_run_graph():
        decision, run = accept_normalized_event(
            seed,
            store=store,
            policy=IngestPolicyConfig.from_env(),
            raw_payload=payload,
            sandbox_mode=sandbox_mode,
        )
        if run is not None:
            if _try_dispatch_bridge(seed, run):
                store.save_run(dict(run))
                return JSONResponse(
                    {
                        "ingest": decision,
                        "run_id": run.get("run_id"),
                        "dispatch_job_id": run.get("dispatch_job_id"),
                        "status": run.get("status"),
                    }
                )
            from raphael_agent.graph import run_stub_graph

            final = run_stub_graph(run)
            store.save_run(dict(final))
            return JSONResponse(
                {
                    "ingest": decision,
                    "run_id": final.get("run_id"),
                    "status": final.get("status"),
                }
            )
        return JSONResponse({"ingest": decision}, status_code=202)

    decision, run = accept_normalized_event(
        seed,
        store=store,
        policy=IngestPolicyConfig.from_env(),
        raw_payload=payload,
        sandbox_mode=sandbox_mode,
    )
    body_out: dict[str, Any] = {"ingest": decision}
    if run is not None:
        _try_dispatch_bridge(seed, run)
        body_out["run_id"] = run["run_id"]
        body_out["status"] = run["status"]
        if run.get("dispatch_job_id"):
            body_out["dispatch_job_id"] = run["dispatch_job_id"]
    return JSONResponse(body_out, status_code=202)


@guarded
async def datadog_webhook(request: Request) -> JSONResponse:
    denied = _intake_auth(request)
    if denied is not None:
        return denied

    from raphael_agent.ingest.apm_webhook import normalize_datadog_webhook

    try:
        payload = await request.json()
    except Exception:  # noqa: BLE001
        return JSONResponse({"error": "invalid_json"}, status_code=400)
    if not isinstance(payload, dict):
        return JSONResponse({"error": "payload_must_be_object"}, status_code=400)

    seed = normalize_datadog_webhook(payload)
    store = _store()
    denied = bind_ingest_scope(request, seed)
    if denied is not None:
        return denied
    sandbox_mode = os.environ.get("RAPHAEL_AGENT_SANDBOX_MODE", "recorded_stub")

    if should_auto_run_graph():
        decision, run = accept_normalized_event(
            seed,
            store=store,
            policy=IngestPolicyConfig.from_env(),
            raw_payload=payload,
            sandbox_mode=sandbox_mode,
        )
        if run is not None:
            if _try_dispatch_bridge(seed, run):
                store.save_run(dict(run))
                return JSONResponse(
                    {
                        "ingest": decision,
                        "run_id": run.get("run_id"),
                        "dispatch_job_id": run.get("dispatch_job_id"),
                        "status": run.get("status"),
                    }
                )
            from raphael_agent.graph import run_stub_graph

            final = run_stub_graph(run)
            store.save_run(dict(final))
            return JSONResponse(
                {
                    "ingest": decision,
                    "run_id": final.get("run_id"),
                    "status": final.get("status"),
                }
            )
        return JSONResponse({"ingest": decision}, status_code=202)

    decision, run = accept_normalized_event(
        seed,
        store=store,
        policy=IngestPolicyConfig.from_env(),
        raw_payload=payload,
        sandbox_mode=sandbox_mode,
    )
    body_out: dict[str, Any] = {"ingest": decision}
    if run is not None:
        _try_dispatch_bridge(seed, run)
        body_out["run_id"] = run["run_id"]
        body_out["status"] = run["status"]
        if run.get("dispatch_job_id"):
            body_out["dispatch_job_id"] = run["dispatch_job_id"]
    return JSONResponse(body_out, status_code=202)


@guarded
async def cloudwatch_webhook(request: Request) -> JSONResponse:
    denied = _intake_auth(request)
    if denied is not None:
        return denied

    from raphael_agent.ingest.apm_webhook import normalize_cloudwatch_webhook

    try:
        payload = await request.json()
    except Exception:  # noqa: BLE001
        return JSONResponse({"error": "invalid_json"}, status_code=400)
    if not isinstance(payload, dict):
        return JSONResponse({"error": "payload_must_be_object"}, status_code=400)

    seed = normalize_cloudwatch_webhook(payload)
    store = _store()
    denied = bind_ingest_scope(request, seed)
    if denied is not None:
        return denied
    sandbox_mode = os.environ.get("RAPHAEL_AGENT_SANDBOX_MODE", "recorded_stub")

    if should_auto_run_graph():
        decision, run = accept_normalized_event(
            seed,
            store=store,
            policy=IngestPolicyConfig.from_env(),
            raw_payload=payload,
            sandbox_mode=sandbox_mode,
        )
        if run is not None:
            if _try_dispatch_bridge(seed, run):
                store.save_run(dict(run))
                return JSONResponse(
                    {
                        "ingest": decision,
                        "run_id": run.get("run_id"),
                        "dispatch_job_id": run.get("dispatch_job_id"),
                        "status": run.get("status"),
                    }
                )
            from raphael_agent.graph import run_stub_graph

            final = run_stub_graph(run)
            store.save_run(dict(final))
            return JSONResponse(
                {
                    "ingest": decision,
                    "run_id": final.get("run_id"),
                    "status": final.get("status"),
                }
            )
        return JSONResponse({"ingest": decision}, status_code=202)

    decision, run = accept_normalized_event(
        seed,
        store=store,
        policy=IngestPolicyConfig.from_env(),
        raw_payload=payload,
        sandbox_mode=sandbox_mode,
    )
    body_out: dict[str, Any] = {"ingest": decision}
    if run is not None:
        _try_dispatch_bridge(seed, run)
        body_out["run_id"] = run["run_id"]
        body_out["status"] = run["status"]
        if run.get("dispatch_job_id"):
            body_out["dispatch_job_id"] = run["dispatch_job_id"]
    return JSONResponse(body_out, status_code=202)


async def get_run(request: Request) -> JSONResponse:
    denied = check_interface_auth(request)
    if denied is not None:
        return denied
    run_id = request.path_params["run_id"]
    run = _store().get_run(run_id)
    if not scoped_run(request, run):
        return error_envelope("not_found", "run not found", status=404)
    return JSONResponse(run)


async def run_feedback_http(request: Request) -> JSONResponse:
    denied = check_interface_auth(request)
    if denied is not None:
        return denied
    run = _store().get_run(request.path_params["run_id"])
    if not scoped_run(request, run):
        return error_envelope("not_found", "run not found", status=404)
    return JSONResponse({"run_id": run["run_id"], "feedback": run.get("feedback_history") or []})


def create_app() -> Starlette:
    return Starlette(
        routes=[
            Route("/health", health, methods=["GET"]),
            Route("/v1/metrics", metrics, methods=["GET"]),
            Route("/v1/pilot/go-nogo", go_nogo, methods=["GET"]),
            Route("/v1/feedback", post_feedback, methods=["POST"]),
            Route("/v1/webhooks/github", github_webhook, methods=["POST"]),
            Route("/v1/webhooks/k8s", k8s_webhook, methods=["POST"]),
            Route("/v1/webhooks/alertmanager", alertmanager_webhook, methods=["POST"]),
            Route("/v1/webhooks/datadog", datadog_webhook, methods=["POST"]),
            Route("/v1/webhooks/cloudwatch", cloudwatch_webhook, methods=["POST"]),
            Route("/v1/runs", list_runs_http, methods=["GET"]),
            Route("/v1/runs", create_run_http, methods=["POST"]),
            Route("/v1/runs/{run_id}/actions", run_action_http, methods=["POST"]),
            Route("/v1/runs/{run_id}/feedback", run_feedback_http, methods=["GET"]),
            Route("/v1/runs/{run_id}", get_run, methods=["GET"]),
            Route("/v1/auth/github/start", github_login_start, methods=["GET"]),
            Route("/v1/auth/github/callback", github_login_callback, methods=["POST"]),
            Route("/v1/auth/logout", logout_http, methods=["POST"]),
            Route("/v1/me", me_http, methods=["GET"]),
            Route("/v1/installation/repositories", installation_repositories_http, methods=["GET"]),
            Route("/v1/connectors", list_connectors_http, methods=["GET"]),
            Route("/v1/connectors", create_connector_http, methods=["POST"]),
            Route("/v1/connectors/{connector_id}", revoke_connector_http, methods=["DELETE"]),
            Route("/v1/tenant", delete_tenant_http, methods=["DELETE"]),
            Route("/v1/webhook-token", webhook_token_http, methods=["GET"]),
        ]
    )




app = create_app()


def main() -> None:
    import uvicorn

    from raphael_agent.production import assert_production_ready, tls_files

    assert_production_ready(listening=True)
    listen = os.environ.get("RAPHAEL_AGENT_LISTEN", "127.0.0.1:8091")
    host, _, port_s = listen.partition(":")
    tls = tls_files()
    uvicorn.run(
        "raphael_agent.http_api.app:app",
        host=host or "127.0.0.1",
        port=int(port_s or "8091"),
        reload=False,
        **({"ssl_certfile": tls[0], "ssl_keyfile": tls[1]} if tls else {}),
    )


if __name__ == "__main__":
    main()
