# Public hardening (webhooks, limits, deletion, retention)

All stricter behaviour is behind the production profile (`RAPHAEL_AUTH_SOURCE=db`) or an env switch. Local and dev paths are unchanged.

## Webhook authenticity

- `/v1/webhooks/github`: HMAC `X-Hub-Signature-256` with `RAPHAEL_GITHUB_WEBHOOK_SECRET`. Unsigned or badly signed requests get 401 for every event type. Missing secret in production is a 401 and a failing health check.
- `/v1/webhooks/{k8s,alertmanager,datadog,cloudwatch}`: send `Authorization: Bearer <tenant webhook token>`. An operator reads the token from `GET /v1/webhook-token`. It is `rw_<tenant_id>.<hmac>` derived from `RAPHAEL_WEBHOOK_TOKEN_SECRET`, valid only on these four routes, and only while the tenant is active. Rotating the secret revokes every token. Operator sessions (`rs_`) still work.
- `GET /health` returns 503 with the list of problems when the production profile is missing `RAPHAEL_GITHUB_WEBHOOK_SECRET`, `RAPHAEL_WEBHOOK_TOKEN_SECRET` (16+ chars) or `RAPHAEL_DATABASE_URL` (when a Supabase store is selected), or has `RAPHAEL_ALLOW_INSECURE_LOCAL=1`. `run.create_app()` and both `main()` entry points raise the same error at startup.
- TLS: `main()` refuses to serve plain HTTP in production unless `RAPHAEL_TLS_CERT_FILE` and `RAPHAEL_TLS_KEY_FILE` are set (uvicorn then serves TLS) or `RAPHAEL_TRUSTED_TLS_PROXY=1`. `RAPHAEL_RUNTIME=vercel` and `VERCEL=1` count as a TLS-terminating proxy. Requests that a proxy saw as `X-Forwarded-Proto: http` get 400 `https_required` in production.

## Rate limits and quotas

Fixed windows, one counter row per bucket in `raphael_core.kv` namespace `rate_limit` (Supabase mode, shared by all instances; in memory otherwise). Exceeding a limit returns 429 with the usual error envelope (`code: rate_limited`, `retryable: true`) and `Retry-After`. Enforcement is on in the production profile; `RAPHAEL_RATE_LIMITS=1` forces it on and `=0` off. Bad or non-positive values fall back to the default.

| Variable | Default | Scope |
| --- | --- | --- |
| `RAPHAEL_RATE_WEBHOOK_PER_IP_PER_MIN` | 300 | every webhook, per source IP, before authentication |
| `RAPHAEL_RATE_WEBHOOK_PER_TENANT_PER_MIN` | 120 | webhooks, per tenant |
| `RAPHAEL_RATE_RUNS_PER_TENANT_PER_MIN` | 20 | `POST /v1/runs` |
| `RAPHAEL_RATE_ACTIONS_PER_TENANT_PER_MIN` | 30 | `POST /v1/runs/{id}/actions` |
| `RAPHAEL_RATE_CONNECTORS_PER_TENANT_PER_HOUR` | 10 | `POST /v1/connectors` |
| `RAPHAEL_RATE_DELETIONS_PER_TENANT_PER_HOUR` | 3 | `DELETE /v1/tenant` |
| `RAPHAEL_QUOTA_RUNS_PER_TENANT_PER_DAY` | 100 | accepted runs per tenant per UTC day, all creation paths |

## Deletion and retention

- `DELETE /v1/tenant` (operator session) with body `{"confirm": "<tenant_id>"}` erases the tenant's runs, raw events, ingest decisions, validated patches, check-run and comment sidecars, feedback and interface-action events, connectors, session grants and sessions that only existed for it, and repository list. The `installation` `deleted` webhook does the same. The tenant row stays as a bare `disabled` tombstone (no login or installation) so a reinstall can reactivate it.
- Retention runs from the daily `/v1/internal/keepalive` cron: `RAPHAEL_RETENTION_DAYS` (default 90, `0` disables) drops runs untouched for that long, their evidence, old events and sidecar rows, stale rate counters, and long-expired sessions and OAuth states. A retention failure never fails the keep-alive.
- Migration `20261218000000_retention_indexes.sql` adds age indexes only.

Not covered: the learning snapshot and healthy-catalog entries are derived, tenant-free aggregates and are left alone. Telemetry events carry no tenant id and are removed by age, not on tenant deletion.
