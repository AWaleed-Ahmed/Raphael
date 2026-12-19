# Changelog

All notable changes to Raphael are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project
intends to follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### 0.1.0 MVP (not yet tagged)

First public MVP: a hosted core and console on Vercel and Supabase, with each
user running their own Ignis connector. Scope is Kubernetes deployment failure
classes; local ML is off. Publishing defaults to dry-run, pull requests are
drafts, and Raphael never merges.

#### Added

- **GitHub sign-in and tenancy.** GitHub App login with core-issued sessions
  (#104), authenticated server proxy in the console (#105), tenants created from
  App installation webhooks (#102), identity store with database-first session
  and connector auth (#101). Design in #100.
- **Connector credentials.** Users issue and revoke Ignis connector tokens;
  only a hash is stored (#103).
- **Connector-local fix loop.** The LLM proposes and validates fixes inside the
  user's Ignis connector with their own key; core stores only the final diff,
  encrypted, and re-checks it (#111, contracts v1.6.x, #106).
- **Vercel + Supabase mode.** Core without local-ML packages (#108), Supabase
  run and identity stores (#109), shared orchestrator state across instances
  (#110), remaining writers on Supabase (#112), and a Vercel entry point with a
  daily keep-alive (#115). Plan and CI harness in #107. Existing JSON/SQLite
  modes are unchanged and remain the default.
- **Container image** for raphael-core with a CI smoke test (#98, #99).
- **Release documentation:** SECURITY.md, PRIVACY.md, TERMS.md,
  `docs/self-host.md`, README hosted and self-host paths (#118).
- **Deploy readiness:** env manifests for core and console, a deploy runbook
  (`docs/deploy-vercel.md`), and a whole-pipeline E2E from signed webhook to
  draft PR on a real kind cluster in CI (#120).
- **Public hardening:** signed webhooks and TLS required in production,
  per-tenant rate limits and a daily run quota, workspace data deletion (also on
  App uninstall) and 90-day retention (#119).
- **Console onboarding:** a four-step setup from installing the App to the first
  Ignis heartbeat, with a pre-filled `helm install` command (#122).
- **Console actions and settings:** cancel, copy fix, retry, error messages per
  code, a Settings page with safety checks, webhook token and data deletion,
  metrics from `/v1/metrics`, and Recent runs search, filters and Load more (#123).

#### Changed

- Production builds show no demo or sample data; demo mode is an explicit
  opt-in, and core refuses simulated sandboxes in production (#121).

- Console loads live runs on first render; Next.js updated to 16.4.6 for a
  security advisory (#116).
- Interface tokens kept out of browser bundles (#68), feedback endpoint
  authenticated (#67), scoped incident and connector authorization (#92).
- Diagnosis ignores startup-probe noise when the sandbox observed a Ready
  workload (#113); retries keep the original manifests as patch input (#114).
- README narrowed to the v1 scope.

#### Fixed

- Tenant isolation in local incident retrieval (#76); unsupported delete patch
  actions rejected (#69); draft PRs bound to validated results (#93).

#### Security

- Production access is read-only; sandbox fixtures use synthetic values.
- Full-history gitleaks 8.30.1 scan of Raphael and Ignis (2026-12-19): no real
  credentials. Raphael's 76 hits are test placeholders, public commit URLs,
  plugin versions and hashes in evidence files; Ignis is clean.
- Private vulnerability reporting is enabled on both repositories.

#### Known gaps before tagging

- Publishing per GitHub installation, one run per incident, repository list,
  feedback history and server-side search (in progress).
- Release gates #85, #86, #87 and #91 are not yet met.
- Local ML, healthy baselines and provider qualification are outside v1.

[Unreleased]: https://github.com/AWaleed-Ahmed/Raphael/commits/main
