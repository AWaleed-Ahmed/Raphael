# Draft body for issue #95 (updated 2026-12-18)

> Paste everything below the line into issue #95. This file is a draft; nothing
> edits the issue automatically. PR numbers refer to `AWaleed-Ahmed/Raphael`.
> Items marked (parallel) are being worked in other sessions at the time of writing.

---

**Track:** release umbrella for the first public MVP (v0.1.0). Updated 2026-12-18 against Raphael `main` (`769b5c5`).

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
- [ ] (parallel) Webhook signatures required by default for non-local deployments
- [ ] (parallel) Per-tenant quotas, rate limits and webhook abuse protection
- [ ] (parallel) Account and data deletion on uninstall; retention job (default 90 days, aligned with #87)

## 3. UI

- [x] Server-side authenticated proxy, no tokens in the browser bundle (#105)
- [x] GitHub login (#105)
- [x] Console loads live runs on first render; Next.js 16.4.6 security bump (#116)
- [ ] Console redesign: new theme, run detail, sign-in and tenancy, grouped Overview, Integrations (**open PR #117**)
- [ ] Onboarding wizard: install the App, pick repositories, install Ignis with a one-line command and token, test the connection
- [ ] Connector status page: online/offline, version, last poll, contract compatibility
- [ ] Live run progress; patch diff view and approve-to-PR action; evidence and audit download
- [ ] Landing page claims limited to the qualified v1 scope (audit done in the release-hygiene PR; copy edits wait for #117)
- [ ] In-app docs links to Privacy, Terms and Security

## 4. Ignis integration

- [x] Ignis contracts pinned through v1.6.2 (#106, #111, #113)
- [x] Connector-local fix loop (`propose_and_validate`) (#111)
- [x] raphael-core container image with CI smoke test (#98)
- [ ] (parallel) Ignis prebuilt binaries for linux/amd64 and linux/arm64, and an Ignis container image
- [ ] (parallel) Install script or Helm chart with least-privilege RBAC and an isolated sandbox namespace
- [ ] Connector handshake: contract-version check and heartbeat shown in the UI
- [ ] Hosted demo Ignis on the mock backend, clearly labeled as mock (optional)
- [ ] Fill in the Ignis README demo

## 5. Hosting and deployment (Vercel + Supabase)

- [x] Vercel mode phases 0 to 5 (#107, #108, #109, #110, #111, #112, #115)
- [ ] (parallel) `docs/deploy-vercel.md`, `vercel.json` and `.env.example` finalised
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

- [x] Secret scan of the full git history of Raphael and Ignis (heuristic pattern scan found only test fixtures; **re-run gitleaks or trufflehog before flipping the repo public**)
- [x] Decide what stays public (recommendations in the release-hygiene PR; owner to confirm)
- [x] README updated to v1 scope, with hosted and self-host paths
- [x] Self-host guide (`docs/self-host.md`)
- [x] `SECURITY.md` (private vulnerability reporting)
- [x] `CHANGELOG.md`
- [x] `PRIVACY.md` and `TERMS.md` as **drafts**
- [ ] Owner reviews PRIVACY.md and TERMS.md
- [ ] Enable GitHub private vulnerability reporting in repository settings
- [ ] Add `Claude outputs/`, `GEMINI.md`, `AGENTS.md` to `.gitignore`; decide on `docs/historical/`, `handoff.md`, evidence files
- [ ] Tag v0.1.0 after #85, #86, #87 and #91, and publish release notes

## Suggested order

1. Finish open work: #117, hardening, Ignis packaging, deploy docs
2. Owner review of everything end to end; UI and fixture testing
3. Phase 6 deploy to Vercel and Supabase
4. #85, #86, #87 against the live deployment
5. #91 pilot
6. Section 6 cleanup, scan again, flip public, tag v0.1.0

Hosting terms change often; recheck Vercel Hobby and Supabase free-tier limits before relying on them.
