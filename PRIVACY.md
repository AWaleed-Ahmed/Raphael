# Privacy

> Plain language, not reviewed by a lawyer. It describes how the hosted service
> behaves; if the code and this page disagree, that is a bug, please report it.

Raphael is a free, non-commercial, open-source personal project. This page says
what the hosted instance stores and why. Self-hosters hold their own data and
choose their own policy.

## What the hosted service stores

| Data | Why | Notes |
| --- | --- | --- |
| GitHub identity: numeric user ID and login, account ID, login and type (user or org) | Sign-in and tenant ownership | The GitHub user token is used during sign-in and then discarded. |
| GitHub App installation ID and the names of the repositories you selected (`owner/name`) | Scope which repositories Raphael may act on | Kept in sync from GitHub webhooks. |
| Sessions | Keep you signed in | Opaque tokens, 7-day expiry, revoked on logout or uninstall. |
| Run records: failure events, fingerprints, status, decisions, diagnosis, final diff | Show you what happened and let you review a fix | Includes the webhook payloads Raphael ingests. |
| Evidence excerpts | Support the diagnosis shown to you | Excerpts of logs, manifests or events. Raphael applies redaction before storing them, but redaction is best effort: do not send secrets to Raphael on purpose. |
| Connector tokens | Authenticate your Ignis connector | Only a SHA-256 hash is stored, plus label, created/last-used/revoked times. The raw token is shown once. |
| Final patch | Let you review and publish | Stored encrypted with a key held only in the hosting environment. |
| Rate-limit counters | Abuse prevention and the daily run quota | Short-lived counters per tenant and per IP address. |
| Basic operational logs | Debug and abuse prevention | Held by the hosting providers. |

## What it does not store

- **No LLM API keys.** Your key and the LLM calls stay in the Ignis connector on
  your cluster. Raphael never receives or stores them.
- No production Secret payloads, and no access to your cluster. The hosted
  service never connects to your cluster; your Ignis connector runs there and
  polls Raphael for work.
- No payment information. There is nothing to buy.
- No advertising or analytics trackers, and no selling or sharing of data.

## Who processes it

- **Vercel** hosts the core and the console.
- **Supabase** (Postgres) stores all state.
- **GitHub** provides sign-in, the App, and webhooks.

These providers process data on my behalf under their own terms. Data leaves
Raphael only to them, and to GitHub when you ask Raphael to publish a draft pull request.
Your own LLM provider sees whatever your connector sends it; that is between you
and them.

## Retention

Run records and evidence are kept for **90 days**, then deleted by a daily
cleanup job. Sessions expire after 7 days. Anonymous operational events that
carry no tenant ID are also removed by age.

## Deletion

- **Delete your workspace's data** yourself from **Settings** in the console
  (operators only). Runs, evidence, feedback, connectors, sessions and the
  repository list are erased in one step; only a disabled marker for the tenant
  ID remains so a re-install starts clean.
- **Uninstalling the GitHub App** does the same erasure automatically.
- **Revoke a connector** at any time from the console.
- **Ask for deletion** if you cannot use the above, by opening a private
  security advisory or a GitHub issue that does not include sensitive data,
  naming your GitHub login. I will delete what is tied to your account and tell
  you when it is done.

## Your choices and contact

You can stop at any time by uninstalling the App. For privacy questions, open an
issue on the repository. Do not put personal or sensitive details in public issues.
If you are in a region with data-protection rights (for example GDPR), you may
ask for access, correction or deletion using the route above.

_Last updated: 2026-12-19._
