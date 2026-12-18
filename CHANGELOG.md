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
- **Release documentation:** SECURITY.md, PRIVACY.md (draft), TERMS.md (draft),
  `docs/self-host.md`, README hosted and self-host paths, release checklist draft.

#### Changed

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
- Full-history secret scan of Raphael and Ignis found no real credentials, only
  test fixtures. Re-run a dedicated scanner before going public.

#### Known gaps before tagging

- Webhook signature enforcement, rate limits, retention and deletion jobs
  (hardening work in progress).
- Console redesign (#117) and onboarding wizard.
- Release gates #85, #86, #87 and #91 are not yet met.
- Local ML, healthy baselines and provider qualification are outside v1.

[Unreleased]: https://github.com/AWaleed-Ahmed/Raphael/commits/main
