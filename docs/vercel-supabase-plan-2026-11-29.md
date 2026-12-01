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

- **New verb `propose_and_validate`** (Ignis #32, tagged `contracts-v1.6.0`; the loop runtime is in Ignis #33, `contracts-v1.6.1`). Core sends typed context and policy constraints: core's allowlist as the writable paths, `must_not` rules and `max_changed_files`. It also sends the deploy manifests and the validation plan.
- **Ignis runs the whole loop locally:** propose with the customer's model, gate, deploy over the pristine clone, validate, and retry with the rejection reason. At most 3 deployed attempts.
- **Budget (option A, decided 2026-11-29):** 120 s per model call for hosted reasoning models, 360 s of model time, and a 900 s loop deadline, all still bounded by the action lease. `RAPHAEL_CONNECTOR_FIX_LOOP_*` in the connector can only lower these.
- **It returns only the validated patch,** with its deploy and validation results. There are no rendered manifests, and rejected attempts carry outcomes, not contents.
- **Core re-checks the final patch** with `check_patch_policy` plus the writable paths and file limit it asked for. A rejection escalates with `fix_loop_recheck_rejected`.
- **Core stores the patch outside run state,** in `FinalPatchStore`. In Vercel mode that's `raphael_core.final_patches`, AES-256-GCM with the run id as associated data and the key only in `RAPHAEL_PATCH_ENCRYPTION_KEY`. Publishing loads it again. A missing or tampered row fails closed with `final_patch_unavailable`.
- **No template fallback from core:** core never sends patch bytes in an action. Persistence strips them, so they would recreate the cross-instance fail-closed problem. If the connector has no model (`unavailable`) or predates the verb, core falls back to today's step-by-step template flow.
- **Switch:** `RAPHAEL_FIX_LOOP=connector`. The default keeps the step-by-step flow.
- **Tests:**
  - contract tests (Ignis `contracts` job);
  - 9 Ignis loop tests against a mock model and a scripted controller;
  - core re-check rejections;
  - the encrypted round trip, tamper and wrong-key tests, and a three-instance Supabase flow (job **`connector-fix-loop`**);
  - the SQL privilege test;
  - the cross-repo end-to-end test `e2e/run_fix_loop_e2e.py` (real dispatch, real Ignis, mock model).

### Phase 4: remaining writers

- **Migration `…_create_events_and_kv.sql`:** `raphael_core.events` for append-only streams and `raphael_core.kv` for namespaced documents. Both have RLS on and no grants. `store/supabase_kv.py` provides `append_event`, `iter_events`, `kv_get`, `kv_put`, and a row-locked `kv_update`.
- **Streams:** feedback (`SupabaseFeedbackRecorder`), telemetry (`record_event`) and the interface action log (`runs.py`).
- **kv namespaces:**
  - command idempotency and rate limits (`open_command_idempotency` and `open_command_rate_limiter`; the rate window is one locked row per repo and actor);
  - check-run and terminal-comment sidecars;
  - the learning snapshot (unless `RAPHAEL_LEARNING_SNAPSHOT` names a file);
  - local healthy-catalog entries.
- **Selection:** sidecars bound to a run store follow that store, because `SupabaseRunStore.root` is `None`, which previously crashed these paths in Vercel mode. The rest follow `RAPHAEL_AGENT_STORE=supabase`. Default mode is unchanged.
- **Tests:** a per-writer round trip, twelve instances racing for a rate limit of three, and catalog entries across instances. A webhook, run create and replay, feedback and escalate flow runs with a **read-only data directory**, and its fixture fails if anything was written under it. The writer tests run in job **`supabase-writers`** on the no-ML Vercel environment; the SQL privilege test runs in **`db-migrations`**.
- **Done when:** the webhook and run-action flow writes nothing to disk. Phase 3b already covers the connector → result flow on Supabase.

### Phase 5: Vercel entry point

- **`api/index.py`** exports `app`: the combined `run.py` application plus `GET /v1/internal/keepalive`.
- **Keep-alive auth:** the endpoint needs `Authorization: Bearer $CRON_SECRET` (constant-time compare) and runs `SELECT 1`. It is closed (503) when `CRON_SECRET` is unset, and database errors are never echoed.
- **`vercel.json`:**
  - rewrites everything to `/api/index`;
  - excludes tests, docs, the frontend, e2e and the ML models from the function;
  - schedules the daily cron (`17 9 * * *`; Hobby allows at most daily) on the keep-alive.
- **`requirements.txt`** (the file Vercel installs) must stay identical to `requirements-vercel.txt`. A phase 1 test checks this.
- **`RAPHAEL_RUNTIME=vercel`:** the lifespan runs no background reaper and no startup `rehydrate()`. The shared-state refresh loads jobs per transaction, and a cold start must not fail jobs another instance holds. Poll, result and renew requests call `reap_expired()` after authentication; Ignis polls about once a second.
- **Tests:**
  - unit tests for keep-alive auth, the lifespan and request-driven reaping;
  - the end-to-end flow across **two independent app instances**: webhook on A → bridge submit → claim on B → result on A → next action from B, with a read-only data directory and a real-database keep-alive. Job **`vercel-entry`** installs only `requirements.txt`, as Vercel does.
  - job **`vercel-bundle`**: `tools/vercel_bundle.py` assembles the bundle from tracked files minus `excludeFiles` plus the dependencies. It checks the bundle is under Vercel's 500 MB Python limit (about 119 MB today), that no ML packages are bundled, and that `api/index.py` imports and serves `/health` from the bundle alone.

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
