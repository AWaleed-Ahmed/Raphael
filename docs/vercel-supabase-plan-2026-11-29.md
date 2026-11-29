# Vercel + Supabase mode: phased plan (2026-11-29)

Status: **in progress.** Replaces the Heroku plan in #95, section 5. Decided on 2026-11-20.

## Goal

Run raphael-core and the console on Vercel, with all state in the linked Supabase
project `Raphael` (Postgres 17), at no cost.

**Rule: no code is deleted.** Every Vercel-mode piece is an *additional* backend
selected by environment variables. Today's mode (JSON/SQLite on disk, `run.py`
under uvicorn, in-process locks, a background lease reaper) stays as it is and
remains the default, and every existing test keeps running against it.

## Why this is additive, not a rewrite

Core already persists every run's dispatch state through store interfaces, and
each connector poll or result is a separate request that advances one step. No
handler waits on Ignis in-process, and the webhook only submits a job.
Vercel-incompatible state is confined to:

| Today | Where | Vercel mode |
|---|---|---|
| Runs, raw events and decisions on disk (JSON/SQLite) | `store/run_store.py`, `store/sqlite_run_store.py`; ten direct `RunStore()` call sites | `SupabaseRunStore`; every call site goes through `open_run_store()` (default unchanged) |
| Identity on SQLite | `identity.py` | `SupabaseIdentityStore` with the same methods |
| Live job states (`Orchestrator.jobs`) and patch bytes (`EphemeralPatchStore`) in memory, behind a process-global `RLock` | `dispatch/orchestrator.py`, `dispatch/patch_store.py` | A Postgres **transaction-scoped advisory lock** (works through the Supabase transaction pooler). Each transaction loads live jobs and patch payloads, runs the unchanged method and saves them back. |
| Background lease reaper (`asyncio` loop) | `dispatch/app.py` | `reap_expired()` at the start of every poll and result; Ignis polls about once a second |
| Feedback, idempotency, rate-limit, check-run, auto-comment, learning and local-catalog files | various | Generic `raphael_core_events` (append) and `raphael_core_kv` tables |
| scikit-learn, numpy, scipy and joblib loaded at startup through one import | `incident_scope.py` → `local_inference.artifacts` | A dependency-free exception module; the ML packages move to the existing `local-inference` extra |

**Patch bytes (decided 2026-11-29): they never leave Ignis mid-flight.**
- Fixes move to a connector-local loop (phase 3b).
- Ignis runs propose → gate → deploy → validate → retry and returns only the final result and diff.
- Core re-checks that diff before showing or publishing it.
- Core stores only the final diff, **encrypted** with a key held only in Vercel env, in a service-role-only table.
- Until phase 3b ships, today's memory-only patch store keeps failing closed across instances.

## Connections

- **Python stores:** `psycopg` (v3) through the **transaction pooler** (port 6543)
  using `RAPHAEL_DATABASE_URL`. Prepared statements are disabled for pooler
  compatibility.
- **Existing REST code** (catalog, telemetry) keeps `SUPABASE_URL` plus the
  service key.
- **New tables:** RLS enabled with no policies, and all privileges revoked from
  `anon` and `authenticated`. They aren't reachable through the public REST API.

## Phases

Each phase is one PR against `main`, with no stacking. It merges only when its CI
jobs are green.

### Phase 0: plan and DB harness

- This document. #95 is updated from Heroku to Vercel plus Supabase.
- New workflow, `vercel-mode.yml`, with job **`db-migrations`**:
  - starts a `supabase/postgres` 17 service container;
  - applies every `supabase/migrations/*.sql` in order;
  - runs every `supabase/tests/*.sql` (the existing self-checking `check_result` convention).
- **Done when:** the existing catalog test passes on PG17 in CI.

### Phase 1: core without ML packages

- `ArtifactUnavailable` gets a dependency-free home. `local_inference.artifacts`
  re-exports it, so the old import path still works.
- The ML packages move to the `local-inference` extra. The CI jobs that use models
  already install that extra.
- **Tests:**
  - a unit test that imports the app and `run.create_app()` with numpy, scipy,
    scikit-learn and joblib blocked;
  - job **`core-without-ml`**: a clean venv without the extra runs that test plus
    a boot smoke test.
- **Done when:** core starts and serves `/health` with none of the ML packages
  installed.

### Phase 2: Supabase run and identity stores

- Migration `…_create_raphael_core_state.sql` creates runs, decisions, raw events,
  events, kv and the identity tables (tenants, tenant repos, users, sessions,
  session access, OAuth states, connectors).
- `SupabaseRunStore` and `SupabaseIdentityStore` are selected by
  `RAPHAEL_AGENT_STORE=supabase` and `RAPHAEL_IDENTITY_STORE=supabase`, with
  `RAPHAEL_DATABASE_URL`.
- The ten `RunStore()` call sites route through `open_run_store()`. The default
  stays JSON.
- **Tests:**
  - backend-contract suites run the **same behavior tests** against JSON, SQLite
    and Supabase;
  - a SQL test checks RLS is on and `anon`/`authenticated` have no grants;
  - job **`supabase-stores`**.
- **Done when:** the contract suites pass on all backends.

### Phase 3: shared orchestrator state

- `SupabaseOrchestratorState`, selected by `RAPHAEL_DISPATCH_STATE=supabase`:
  - takes a Postgres transaction-scoped advisory lock (the same serialization as today's process lock);
  - loads the live job states;
  - runs the unchanged method;
  - saves the states back.
- **No patch bytes are stored.**
- Request-driven reaping when `RAPHAEL_RUNTIME=vercel`. The background reaper stays for the default runtime.
- **Tests:**
  - the existing orchestrator, tenant-queue and connector-credential suites rerun on Supabase state;
  - a **concurrency test**: two orchestrator instances on separate connections race to claim one job, exactly one wins, and a late result from the loser is rejected;
  - reaping on poll;
  - job **`supabase-orchestrator`**.

### Phase 3b: connector-local fix loop (contracts-v1.6.0)

- **New verb `propose_and_validate`:** core sends the context plus policy constraints. These are the writable paths and forbidden-change rules.
- **Ignis runs the whole loop locally:** propose (model first, deterministic template fallback), gate, deploy, validate, retry (maximum 3).
- **The loop has a time budget** of about **3 minutes**, replacing the 60 s per-call limit.
- **It returns only the final outcome and diff.** Core re-applies its gates to that diff, then stores it encrypted for the dashboard.
- **Tests:**
  - contract tests;
  - an Ignis loop against a mock model and the mock backend;
  - core re-check rejection of a forbidden diff;
  - the encrypted diff round trip;
  - the cross-repo end-to-end test.

### Phase 4: remaining writers

- Feedback, GitHub-command idempotency and rate limits, check-run and
  auto-comment state, learning output and the local catalog use the events and
  kv tables in Supabase mode.
- **Tests:** a per-writer round trip on Supabase, plus "no file under the data
  directory is written in Vercel mode" (the data directory is a read-only temp
  directory in that test). Job **`supabase-writers`**.
- **Done when:** a full webhook → connector → result flow writes nothing to disk.

### Phase 5: Vercel entry point

- `api/index.py` exports the combined ASGI app. The core project gets a
  `vercel.json` with routes and a **daily keep-alive cron** that calls an
  authenticated `/v1/internal/keepalive` endpoint, which runs one query so the
  free project doesn't pause. Vercel requirements exclude the ML extra.
- **Tests:**
  - an end-to-end test across **two independent app instances**, simulating two
    serverless instances on one database: webhook → job submit → connector claim
    on instance B → result on instance A → next action;
  - keep-alive authentication;
  - job **`vercel-bundle`**: installs the Vercel requirements and asserts the
    unpacked size is under the function limit.
- **Done when:** the multi-instance end-to-end test passes and the bundle fits.

### Phase 6: deploy

- Restore the paused Supabase project, then apply migrations with `supabase db push`.
- Create the Vercel projects (core and console) and set their environment.
  **Secrets** (the database URL, GitHub App keys, webhook secret, cron secret) are
  entered by the owner, not by tooling.
- Create the GitHub App with the manifest flow, using the real URLs.
- **Tests:** the manual `post-deploy-smoke` workflow checks the live URLs:
  - `/health`;
  - 401 without credentials;
  - a webhook with a bad signature gets 401;
  - login start returns a GitHub authorize URL;
  - keep-alive with the cron secret.
- **Done when:** the smoke test passes on production.

## Out of scope

- Multi-region deployment.
- Removing the existing runtime.
- Local ML on Vercel (it stays off, as v1 already requires).
