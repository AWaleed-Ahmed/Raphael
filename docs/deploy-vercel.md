# Deploy Raphael to Vercel + Supabase

Ordered steps for the owner. Nothing here is automated: you create the projects and
enter every secret yourself. Background and design: [vercel-supabase-plan-2026-11-29.md](vercel-supabase-plan-2026-11-29.md).
Every variable is explained in [`.env.example`](../.env.example) (core) and
[`frontend/.env.example`](../frontend/.env.example) (console).

You end up with:

| Piece | Where | What it is |
| --- | --- | --- |
| **core** | Vercel project 1 (repo root) | `api/index.py`: webhooks, runs, auth, dispatch, keep-alive cron |
| **console** | Vercel project 2 (`frontend/`) | Next.js UI; proxies `/api/core/*` and `/auth/*` to core |
| **database** | Supabase project | Postgres, schema `raphael_core` (no Data API exposure) |
| **GitHub App** | github.com | Webhooks in, sign-in, draft PRs out |
| **Ignis** | the customer's cluster | Polls core outbound, runs the sandbox, calls the model |

## Read first: known limits

These are properties of the code as it stands, found while proving the pipeline. None blocks a first deploy; all affect use.

1. **~~One installation can publish.~~ Fixed.** Publishing mints its token from the run's own tenant installation (recorded when the App is installed). `RAPHAEL_GITHUB_INSTALLATION_ID` is only a fallback for a legacy single-tenant setup where the tenant is unknown to the identity store; a tenant that is known but has no installation fails closed with `installation_required`.
2. **Connector polling vs Vercel Hobby quotas.** Ignis polls core every 1000 ms by default, about 2.6 million requests a month per connector, which is over Hobby's function-invocation allowance (check the current numbers on Vercel's pricing page; it was 1 million). Set `RAPHAEL_CONNECTOR_POLL_INTERVAL_MS=10000` on the connector (about 260 000 a month; jobs start up to 10 s later). Measured locally: an idle poll costs about 5 ms of CPU.
3. **~~Two run rows per incident.~~ Fixed.** A webhook still creates the ingest record `ghw-…` (it holds dedupe and cooldown state), but once the dispatch job takes the incident the record is closed (`cancelled`, `superseded_by` the job run) and hidden from `GET /v1/runs` and the metrics. The console shows one run per incident, the `<uuid>` job run, which carries `incident_run_id` back to the record.
4. **Hobby function limit is 60 s** (`vercel.json`). Publishing runs inside the connector's final result request and takes about a second against a fast GitHub; a very slow GitHub could hit the limit and the run would fail closed, not hang.
5. **Supabase free projects pause after 7 idle days.** The daily cron (step 3) prevents it. If the project is paused now, restore it first.
6. **Live publishing is off by default** (`RAPHAEL_PARTNER_MODE=dry_run`). Turn it on only after the smoke test.

## 0. Before you start (about 15 min, no accounts touched)

```bash
# the function bundle fits Vercel's 500 MB limit (about 121 MB) and imports on its own
python tools/vercel_bundle.py --out /tmp/vercel-bundle
# the whole chain runs: needs an Ignis binary, see e2e/README.md
E2E_IGNIS_BIN=/path/to/raphael-sandbox-controller python e2e/run_vercel_pipeline_e2e.py
```

Generate the secrets you will paste in later (keep them in your password manager):

```bash
openssl rand -hex 32     # RAPHAEL_GITHUB_WEBHOOK_SECRET
openssl rand -hex 32     # CRON_SECRET
openssl rand -base64 32  # RAPHAEL_PATCH_ENCRYPTION_KEY (back this up: losing it orphans stored patches)
openssl rand -hex 32     # RAPHAEL_WEBHOOK_TOKEN_SECRET (signs the k8s/APM webhook bearer tokens)
```

## 1. Supabase: project and migrations

1. [supabase.com/dashboard](https://supabase.com/dashboard) → the `Raphael` project. If it says **Paused**, click **Restore project** and wait until it is healthy.
2. Get the **transaction pooler** connection string: **Connect → Transaction pooler** (host `…pooler.supabase.com`, port **6543**). Use this, not the direct host: Vercel is IPv4-only and the direct host is IPv6 on the free plan. Keep it for step 3 as `RAPHAEL_DATABASE_URL`.
3. Back up, then apply the ten migrations from the repo root (this is the only step that changes the database):

   ```bash
   npm ci                                   # installs the pinned Supabase CLI
   npx supabase login
   npx supabase link --project-ref <project-ref>
   npx supabase db dump --linked -f backup-before-raphael.sql   # rollback aid (runs pg_dump in Docker; or use Dashboard → Database → Backups)
   npx supabase db push --dry-run           # lists exactly what will run
   npx supabase db push
   ```

4. Check: dashboard → **Table editor** → schema `raphael_core` has `runs`, `tenants`, `connectors`, `kv`, `events`, `final_patches` (RLS on, no policies). The same migrations are proven in CI on an empty Postgres 17 (job `db-migrations`).

## 2. Vercel: the two projects

Create both from the same GitHub repo (**Add New → Project**). Do not deploy yet; you need their URLs first.

**Project 1, core**

| Setting | Value |
| --- | --- |
| Name | e.g. `raphael-core` (gives `raphael-core.vercel.app`) |
| Root Directory | `.` (repo root) |
| Framework Preset | Other |
| Install / Build / Output | leave empty (`vercel.json` skips the Node install; Python deps come from `requirements.txt`) |
| Python | pinned to 3.12 by `.python-version` |

**Project 2, console**

| Setting | Value |
| --- | --- |
| Name | e.g. `raphael-console` |
| Root Directory | `frontend` |
| Framework Preset | Next.js (detected) |
| Node.js Version | 24.x (`package.json` requires `>=24.22.1 <25`) |
| Build Command | leave as is (`frontend/vercel.json` sets `VITE_RAPHAEL_API_URL=/api/core`; without it the console has no core and shows an error; demo data only appears with the explicit `VITE_RAPHAEL_DEMO=1`, never set it in Vercel) |

Write down the two production URLs: `CORE = https://<core>.vercel.app`, `CONSOLE = https://<console>.vercel.app`.
Set environment variables for **Production only**. Leave **Preview** empty: previews then have no database and fail closed instead of writing to production.

## 3. Vercel: environment variables

Enter every secret yourself in **Settings → Environment Variables**. Values and meaning: [`.env.example`](../.env.example).

**core** (the GitHub rows come from step 4; add them now as placeholders if you like, then fill in):

| Variable | Value |
| --- | --- |
| `RAPHAEL_RUNTIME` | `vercel` |
| `RAPHAEL_AGENT_STORE`, `RAPHAEL_IDENTITY_STORE`, `RAPHAEL_DISPATCH_STATE` | `supabase` |
| `RAPHAEL_DISPATCH_BRIDGE_ENABLED` | `1` |
| `RAPHAEL_AUTH_SOURCE` | `db` |
| `RAPHAEL_FIX_LOOP` | `connector` |
| `RAPHAEL_DATABASE_URL` | pooler string from step 1 |
| `CRON_SECRET` | generated in step 0 |
| `RAPHAEL_PATCH_ENCRYPTION_KEY` | generated in step 0 (base64, 32 bytes) |
| `RAPHAEL_WEBHOOK_TOKEN_SECRET` | generated in step 0; missing = `/health` 503 and startup fails |
| `RAPHAEL_GITHUB_WEBHOOK_SECRET` | generated in step 0 |
| `RAPHAEL_GITHUB_APP_ID`, `RAPHAEL_GITHUB_APP_PRIVATE_KEY`, `RAPHAEL_GITHUB_APP_CLIENT_ID`, `RAPHAEL_GITHUB_APP_CLIENT_SECRET` | from the GitHub App (step 4) |
| `RAPHAEL_GITHUB_OAUTH_REDIRECT_URI` | `CONSOLE/auth/callback` |
| `RAPHAEL_GITHUB_INSTALLATION_ID` | leave unset. Each tenant publishes with its own installation; this is only the legacy single-tenant fallback |

Do **not** set `RAPHAEL_ALLOW_INSECURE_LOCAL`, `RAPHAEL_INTERFACE_TOKEN(S)`, `RAPHAEL_DISPATCH_TOKENS`, `RAPHAEL_LLM_*` or any `GITHUB_TOKEN`; the model key lives in the user's Ignis. Leave `RAPHAEL_PARTNER_MODE` / `RAPHAEL_PUBLISH_MODE` unset (dry run).

**console**: nothing else.

| Variable | Value | Without it |
| --- | --- | --- |
| `RAPHAEL_CORE_URL` | `CORE` (no trailing slash) | sign-in and every API call fail (`/?login=unavailable`) |
| `VITE_RAPHAEL_GITHUB_APP_SLUG` | the App's slug from `github.com/apps/<slug>` | the first-run setup page has no "Install on GitHub" button |
| `VITE_RAPHAEL_DISPATCH_URL` | `CORE`: the public URL Ignis polls. It is a **build-time** variable, so redeploy the console after setting it | nothing breaks, but the setup page's `helm upgrade --install` command shows `raphael.url=<raphael-url>` and each person must type your core URL into a field before the command is correct. A wrong value here gives every new user a command that points Ignis at the wrong place. The console cannot infer it, because it reaches core through its own `/api/core` proxy, not at the address Ignis needs |

**Cron.** `vercel.json` schedules `GET /v1/internal/keepalive` daily at 09:17 UTC. Vercel sends `Authorization: Bearer $CRON_SECRET` itself because the variable is named `CRON_SECRET`. Crons run on production deployments only.

## 4. GitHub App

github.com → **Settings → Developer settings → GitHub Apps → New GitHub App**.

| Setting | Value |
| --- | --- |
| Homepage URL | `CONSOLE` |
| **Callback URL** | `CONSOLE/auth/callback` (identical to `RAPHAEL_GITHUB_OAUTH_REDIRECT_URI`; the console redirects `/auth/callback` to `/auth/callback/` keeping the query, which GitHub accepts) |
| Request user authorization (OAuth) during installation | off (sign-in is the console's job) |
| Webhook → Active | on |
| **Webhook URL** | `CORE/v1/webhooks/github` |
| **Webhook secret** | the `RAPHAEL_GITHUB_WEBHOOK_SECRET` from step 0 |
| Repository permissions | Contents: read & write · Pull requests: read & write · Issues: read & write · Checks: read & write · Actions: read · Deployments: read · Metadata: read |
| **Organization permissions** | **Members: read** (without it org admins sign in as readers, not operators) |
| **Subscribe to events** | **Installation**, **Installation repositories**, Workflow run, Check run, Deployment status, Issues, Issue comment, Pull request |
| Where can it be installed | Only on this account |

Installation and Installation repositories are what create your tenant and its repository list. Without them every later webhook is refused.

Then on the app's page: note **App ID**; **Client ID**; **Generate a new client secret**; **Generate a private key** (a `.pem`). Paste into core's variables from step 3. The private key goes in whole into `RAPHAEL_GITHUB_APP_PRIVATE_KEY` (newlines may be typed as `\n`).

## 5. First deploy and install

1. Vercel: deploy **core** (Deployments → Redeploy, or push to `main`). Watch the build log: it should install `requirements.txt` only (no `npm install`) and finish without errors.
2. Deploy **console**.
3. GitHub: app → **Install App** → choose your account → **Only select repositories**.
4. App → **Advanced → Recent Deliveries**: the `installation` delivery must show **202**. Anything else: step "If something is wrong" below.
5. Nothing to copy: core records the installation id from the `installation` delivery (step 4) and publishes through it. Check the console's onboarding "Choose repositories" step lists your repositories.
6. Open `CONSOLE`, **Sign in with GitHub**; you land on `/console/`. Your tenant id is `gh-<your GitHub account id>`.
7. Create a **connector token**. The console at this commit has no connector screen (it is in the open console work), so use the API with your session: browser dev tools → Application → Cookies → copy the value of `raphael_session`, then:

   ```bash
   curl -s -X POST CORE/v1/connectors -H "Authorization: Bearer <raphael_session value>" \
     -H "Content-Type: application/json" -d '{"label":"my cluster"}'
   # {"connector_id":"…","tenant_id":"gh-…","label":"my cluster","token":"…"}  <- shown once
   ```

   This needs the operator role: the owner of a personal account, or an active admin of the organization.

## 6. Connect Ignis

On the machine or cluster you want to investigate (packaging is in the Ignis repo):

```bash
export RAPHAEL_CONNECTOR_DISPATCH_URL=<CORE>
export RAPHAEL_CONNECTOR_TENANT_ID=gh-<account id>
export RAPHAEL_CONNECTOR_TOKEN=<token from the console>
export RAPHAEL_CONNECTOR_POLL_INTERVAL_MS=10000    # see known limit 2
# the model for the fix loop stays here (BYOK): RAPHAEL_CONNECTOR_LLM_BASE_URL / _MODEL / key
```

Use an Ignis build at `CONTRACTS_VERSION` (`contracts-v1.6.2` or later); the connector fix loop needs the `propose_and_validate` verb. After its first poll the connector's *last used* time appears in `GET /v1/connectors`.

## 7. Smoke test

Replace `CORE`, `CONSOLE`, `CRON_SECRET`. Expected result in the comment.

```bash
curl -s -o /dev/null -w "%{http_code}\n" CORE/health                                  # 200
curl -s -w " %{http_code}\n" CORE/v1/runs                                              # 401, no data
curl -s -w " %{http_code}\n" -X POST CORE/v1/webhooks/github -d '{}'                   # 401 (unsigned)
curl -s CORE/v1/auth/github/start                                                      # {"authorize_url":"https://github.com/login/oauth/authorize?client_id=…","state":…}
curl -s -w " %{http_code}\n" CORE/v1/internal/keepalive                                # 401
curl -s -w " %{http_code}\n" -H "Authorization: Bearer $CRON_SECRET" CORE/v1/internal/keepalive   # {"ok":true} 200 (database reachable)
curl -s -o /dev/null -w "%{http_code} %{redirect_url}\n" CONSOLE/auth/login/           # 303 https://github.com/login/oauth/authorize?...
curl -s -w " %{http_code}\n" CONSOLE/api/core/v1/runs/                                 # 401 (no session)
```

Then, in order:

1. Sign in on the console; **Runs** loads (empty is fine), not demo data (demo shows runs named `run-kgroot-7f31`; if you see them the console was built without `/api/core`).
2. The connector has a recent *last used* time (`GET CORE/v1/connectors` with the same session bearer).
3. Trigger one failing workflow in an installed repo whose manifests Ignis can reproduce. A run appears with a diagnosis (the local proof took seconds; a real cluster takes minutes). With the default dry-run settings the result is a *dry-run* PR link (a `/compare/…?raphael_dry_run=1` URL), which is the success state for this first pass.
4. Only now, if you want real draft PRs: set `RAPHAEL_PARTNER_MODE=allowlist`, `RAPHAEL_PUBLISH_MODE=live`, `RAPHAEL_LIVE_PUBLISH_FAILURE_CLASSES=probe_misconfiguration`, redeploy core, repeat step 3.

## If something is wrong

| Symptom | Likely cause |
| --- | --- |
| Webhook delivery shows 401 | secret differs between GitHub and `RAPHAEL_GITHUB_WEBHOOK_SECRET`; or you pasted it with a trailing newline |
| 401 on `installation` only after a *new* secret | redeploy core: env changes apply to new deployments only |
| Webhook 202 but no run for a repo | `installation` was never received (no tenant), or the repo is not selected for the app |
| Sign-in bounces to `/?login=failed` | callback URL and `RAPHAEL_GITHUB_OAUTH_REDIRECT_URI` differ, or client secret wrong |
| `/?login=unavailable` | console `RAPHAEL_CORE_URL` unset or wrong |
| Console says "Couldn’t load your runs" | console built without `VITE_RAPHAEL_API_URL`, or `RAPHAEL_CORE_URL` is wrong/unreachable; redeploy without overriding the build command |
| Console shows `run-kgroot-7f31` | `VITE_RAPHAEL_DEMO=1` was set in the build environment; remove it and redeploy |
| Run finishes but publishing says `installation_required` | the tenant has no GitHub App installation on record (App uninstalled, or the `installation` webhook was never delivered). Reinstall the App on the account |
| `keepalive` returns 503 | `CRON_SECRET` unset on core |
| `/health` returns 503 listing problems | a production secret is missing, usually `RAPHAEL_WEBHOOK_TOKEN_SECRET` or `RAPHAEL_GITHUB_WEBHOOK_SECRET` |
| Jobs never leave `pending` | connector token revoked, wrong tenant id, or `RAPHAEL_DISPATCH_BRIDGE_ENABLED` not `1` |
| Run ends `final_patch_unavailable` | `RAPHAEL_PATCH_ENCRYPTION_KEY` missing or changed between requests |
| 500s with database errors in the log | `RAPHAEL_DATABASE_URL` is the direct host (IPv6) instead of the pooler |

Function logs: Vercel project → **Logs**.

## Rollback

| Want | Do |
| --- | --- |
| Undo a bad code deploy | Vercel → project → **Deployments** → a previous good deployment → **Instant Rollback** / **Promote to Production** (no rebuild; Hobby may only offer the previous deployment) |
| Stop all publishing now | GitHub App → **Webhook → Active** off (stops intake). Fastest and needs no redeploy |
| Stop one connector | `curl -X DELETE CORE/v1/connectors/<connector_id> -H "Authorization: Bearer <raphael_session>"` (it stops getting jobs at once) |
| Stop opening PRs but keep diagnosing | set `RAPHAEL_PARTNER_MODE=dry_run` (or remove it) and redeploy core |
| Undo a migration | Migrations are forward-only. Restore from `backup-before-raphael.sql` into a new project, or write a new migration. The older catalog migrations create tables in `public`; the Vercel-mode state is all under `raphael_core` |
| Remove Raphael entirely | Uninstall the GitHub App; delete both Vercel projects; `drop schema raphael_core cascade` in the Supabase SQL editor |

Secrets that leaked: rotate the webhook secret (GitHub app + core variable, redeploy), the client secret, or the private key at the GitHub App page; revoke connector tokens (`DELETE /v1/connectors/<id>`); generate a new `CRON_SECRET`. Rotating `RAPHAEL_PATCH_ENCRYPTION_KEY` makes stored final patches unreadable, which only fails runs currently in flight.

## What was proven before you deploy

Run in CI on every change (`vercel-mode.yml`, `cross-repo-e2e.yml`): migrations apply to an empty Postgres 17 and the SQL privilege tests pass; core boots with exactly the Vercel dependencies; the function bundle fits and imports; two independent app instances share one database; and the **whole pipeline** (`e2e/run_vercel_pipeline_e2e.py`): signed webhook → core → real Ignis → sandbox on a real kind cluster → validated patch → draft PR on a recorded fake GitHub. See that script's docstring for exactly what is real and what is faked.

Not covered, so smoke-test them yourself: the real GitHub (App token exchange, webhook delivery, the OAuth callback exchange), Vercel's runtime and cron, Supabase's pooler, and a real model behind Ignis.
