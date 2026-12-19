# Body for issue #95 (updated 2026-12-19)

> Everything below the line is the body of issue #95. PR numbers refer to
> `AWaleed-Ahmed/Raphael` unless prefixed `Ignis`. Items marked (in progress) have
> an open branch at the time of writing.

---

**Track:** release umbrella for the first public MVP (v0.1.0). Updated 2026-12-19 against Raphael `main` (`abb6ad2`).

## 0. Decisions

- [x] **Who runs Ignis:** Raphael core and console are hosted; users run Ignis themselves through the outbound connector. We never run untrusted repos on our own infrastructure.
- [x] **v1 supported scope:** Kubernetes failure classes; local ML off. The LLM runs in the user's Ignis connector with their own key (OpenAI-compatible or local). It proposes first, deterministic templates second; gates and sandbox validation stay authoritative, and image-pull fixes stay deterministic-only. **Raphael never stores the key.**
- [x] **Free, open source, non-commercial personal project.** Core and console run on **Vercel Hobby**, all state in **Supabase**. Delivered as an additive Vercel mode with no code removed (`docs/vercel-supabase-plan-2026-11-29.md`). *Supersedes the Heroku and Oracle VM plans.*
- [x] **No per-tenant encrypted BYOK keys in core.** *Supersedes the old "per-tenant BYOK keys, encrypted at rest" item.*

## 1. Existing release gates

- [ ] #85: five frozen real cases, at least 4 correct minimal fixes, three consecutive demos under 10 minutes
- [ ] #86: load, restart, cancellation and sandbox-cleanup qualification on the deployed backend
- [ ] #87: real alert destination, evidence retention policy (default 90 days), practiced rollback
- [ ] #91: supervised five-incident dry-run pilot with a go/no-go
- [ ] Optional tracks: keep off and exclude from claims unless qualified
  - [ ] #88 local ML (kept off in v1; #94 merged)
  - [ ] #89 Supabase healthy baselines (not in v1)
  - [ ] #90 BYOK providers (v1 BYOK runs in the connector; qualify the providers you document)

## 2. Backend: multi-user support

- [x] Identity store, DB-first session and connector auth (#101)
- [x] Self-serve tenants created from GitHub App installation webhooks (#102)
- [x] Connector credential API: user-issued Ignis tokens, stored hashed (#103)
- [x] GitHub App login with core-issued sessions (#104)
- [x] Durable Postgres/Supabase stores for runs and identity, replacing local disk (#109)
- [x] Shared orchestrator state across instances, so no single-instance requirement (#110)
- [x] Durable patch handling: bytes stay in the connector; only the final diff is stored, encrypted (#111, #112)
- [x] Core runs without local-ML packages (#108) and has a Vercel entry point (#115)
- [x] Auth and tenancy design recorded (#100)
- [x] Webhook signatures and TLS required in production; per-tenant webhook bearer for k8s and APM sources (#119)
- [x] Per-tenant quotas, rate limits and webhook abuse protection (#119)
- [x] Workspace data deletion, also on App uninstall; daily 90-day retention job (#119)
- [x] Production refuses simulated sandboxes and demo defaults (#121)
- [ ] (in progress) Publish with each tenant's own GitHub installation (today one global installation ID)
- [ ] (in progress) One run per incident (a stray `ghw-…` run stays `pending` today)
- [ ] (in progress) Repository list API, `installation_id` and `publish_mode` in `/v1/me`, feedback history, server-side run search

## 3. UI

- [x] Server-side authenticated proxy, no tokens in the browser bundle (#105)
- [x] GitHub login (#105)
- [x] Console loads live runs on first render; Next.js 16.4.6 security bump (#116)
- [x] Console redesign: theme, run detail with diff, sign-in and tenancy, grouped Overview, Integrations (connectors and sources) (#117)
- [x] No demo or sample data in production; honest error and empty states; landing "Sign in" (#121)
- [x] Onboarding wizard: install the App, repositories, connector token with a pre-filled `helm install`, wait for the first heartbeat (#122)
- [x] Run actions (cancel, copy fix, retry), Settings (safety checks, webhook token, data deletion), real metrics, Recent runs search and filters (#123)
- [ ] (in progress) Onboarding lists selected repositories; helm command uses the published chart
- [ ] Connector version and contract compatibility shown in the UI (Ignis sends the headers; core does not store them yet)
- [ ] Evidence and audit download
- [ ] In-app links to Privacy, Terms and Security

## 4. Ignis integration

- [x] Ignis contracts pinned through v1.6.2 (#106, #111, #113)
- [x] Connector-local fix loop (`propose_and_validate`) (#111)
- [x] raphael-core container image with CI smoke test (#98)
- [x] Ignis container image (amd64 and arm64, CI build) and tag-triggered release binaries (Ignis #35)
- [x] Helm chart, no cluster-admin; RBAC is cluster-wide because each run gets its own namespace, so a non-production cluster is recommended (Ignis #35)
- [x] Connector handshake: contract-version check, refuses jobs on mismatch; version headers on every poll (Ignis #35)
- [x] Ignis README install, verify and uninstall steps (Ignis #35)
- [ ] (in progress) Poll every 10 s with backoff to 60 s when idle (today 1 s, over Vercel Hobby's allowance)
- [ ] (in progress) Publish the image to `ghcr.io/awaleed-ahmed/ignis` and the chart to `oci://ghcr.io/awaleed-ahmed/charts/ignis` on release
- [ ] Cut the first Ignis `vX.Y.Z` release, then make both GHCR packages public
- [ ] Hosted demo Ignis on the mock backend (dropped for v1: production refuses mock sandboxes)

## 5. Hosting and deployment (Vercel + Supabase)

- [x] Vercel mode phases 0 to 5 (#107, #108, #109, #110, #111, #112, #115)
- [x] `docs/deploy-vercel.md`, `vercel.json` and env manifests for core and console, guarded by a test (#120)
- [x] Whole-pipeline E2E (signed webhook to draft PR, real kind cluster) in CI (#120)
- [ ] Supabase project: migrations applied, RLS verified, free-tier pause handled (daily keep-alive cron exists)
- [ ] Vercel projects for core and console, with environment variables set
- [ ] Domain, DNS and TLS (or use the Vercel domain)
- [ ] **GitHub App settings (manual):**
  - [ ] subscribe to *Installation* and *Installation repositories* events; set the webhook secret to `RAPHAEL_GITHUB_WEBHOOK_SECRET`
  - [ ] register the console callback URL; set `RAPHAEL_GITHUB_APP_CLIENT_ID`, `RAPHAEL_GITHUB_APP_CLIENT_SECRET` and `RAPHAEL_GITHUB_OAUTH_REDIRECT_URI` on core
  - [ ] grant *Organization → Members: read* so org admins become operators
- [ ] Secrets only in Vercel/Supabase environment, none in git
- [ ] Database backups with a tested restore (Supabase free tier has limited backups; export plan)
- [ ] Uptime monitoring and an alert route (with #87)
- [ ] Phase 6: deploy, **after** the owner's end-to-end review and UI/fixture testing

## 6. Public release hygiene

- [x] Full-history gitleaks 8.30.1 scan of Raphael and Ignis (2026-12-19): no real credentials; Raphael's 76 hits are test placeholders, public commit URLs and hashes, Ignis is clean
- [x] Decide what stays public: `Claude outputs/`, `GEMINI.md`, `AGENTS.md` ignored and never committed (#118)
- [x] README updated to v1 scope, with hosted and self-host paths
- [x] Self-host guide (`docs/self-host.md`)
- [x] `SECURITY.md`; private vulnerability reporting enabled on Raphael and Ignis
- [x] `CHANGELOG.md`
- [x] `PRIVACY.md` and `TERMS.md` reviewed against the shipped behaviour (deletion, retention, quotas, connector permissions); not reviewed by a lawyer
- [ ] Decide on `docs/historical/`, `handoff.md` and evidence files with tenant or commit details
- [ ] Tag v0.1.0 after #85, #86, #87 and #91, and publish release notes

## Suggested order

1. Finish the in-progress backend gaps and Ignis polling and publishing
2. First Ignis release; make the GHCR packages public
3. Owner review end to end; UI and fixture testing
4. Phase 6 deploy to Vercel and Supabase (`docs/deploy-vercel.md`)
5. #85, #86, #87 against the live deployment
6. #91 pilot, then tag v0.1.0

Hosting terms change often; recheck Vercel Hobby and Supabase free-tier limits before relying on them.
