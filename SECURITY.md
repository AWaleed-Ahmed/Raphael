# Security policy

Raphael is a free, open-source personal project. Security reports are welcome and
taken seriously, but this is maintained by one person, so the response times
below are targets, not guarantees.

## Supported versions

| Version | Supported |
| --- | --- |
| `main` (and the hosted service built from it) | Yes |
| Tagged `v0.1.x` MVP releases, once tagged | Latest tag only |
| Older branches, forks and historical docs | No |

Only the latest `main` and the latest tag receive fixes. Self-hosted
deployments are responsible for updating themselves.

## Reporting a vulnerability

Please report privately through GitHub's private vulnerability reporting:

1. Open the [Security tab](https://github.com/AWaleed-Ahmed/Raphael/security) of this repository.
2. Choose **Report a vulnerability** and describe the issue.

Do not open a public issue or pull request for a vulnerability, and do not post
exploit details in discussions. If the same issue affects the sandbox executor,
report it in the [Ignis repository](https://github.com/AWaleed-Ahmed/Ignis/security) instead.

Helpful details: affected component and commit, steps to reproduce, expected
and actual impact, and whether tenant data or credentials are exposed.

## What to expect

These are best-effort targets:

- Acknowledgement within 7 days.
- A first assessment (accepted, needs more information, or out of scope) within 14 days.
- A fix or mitigation plan for confirmed high-impact issues within 90 days,
  sooner where practical. I will tell you if that will slip.
- Credit in the changelog and advisory if you want it. There is no bug bounty.

Please give me reasonable time to fix an issue before disclosing it publicly.

## Scope

In scope:

- This repository: the core (`agent/`, `dispatch/`, `api/`), the console
  (`frontend/`), database migrations (`supabase/`) and the container image.
- The hosted Raphael service run from this repository.
- Authentication and tenancy: GitHub login, sessions, tenant isolation,
  connector tokens, webhook signature checks.
- Anything that lets a tenant read or change another tenant's data, bypass
  dry-run publishing, cause an unreviewed write to a repository, or extract
  secrets or tokens.
- Secret or credential leaks in the repository or its history.

Out of scope:

- Denial of service, load or rate-limit volume testing against the hosted
  service, and spam.
- Social engineering, physical attacks, and attacks on a reporter's own
  GitHub account, Vercel, Supabase or LLM provider accounts.
- Vulnerabilities in third-party services (GitHub, Vercel, Supabase, your LLM
  provider) or in dependencies with no demonstrated impact on Raphael. Report
  those upstream.
- Findings that need an already-compromised connector host or a leaked
  token the user published themselves.
- Missing hardening headers or best-practice suggestions without a concrete
  impact.
- Test fixtures that contain fake credentials on purpose (for example under
  `agent/fixtures/`, `e2e/fixtures/`, `evals/`).
- Demo-mode console data.

## Safe harbour

Good-faith research that stays within this scope, avoids other people's data,
and does not degrade the service will not be pursued. Use your own tenant and
test repositories.
