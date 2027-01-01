<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="frontend/public/logo-white.png" />
    <source media="(prefers-color-scheme: light)" srcset="frontend/public/logo-dark.png" />
    <img src="frontend/public/logo-dark.png" alt="Raphael wing mark" width="150" height="100" />
  </picture>
  <h1>Raphael</h1>
  <p>Investigate failed deployments. Test a repair. Send it for review.</p>
  <p>
    <a href="https://github.com/AWaleed-Ahmed/Raphael/actions/workflows/ci.yml"><img src="https://github.com/AWaleed-Ahmed/Raphael/actions/workflows/ci.yml/badge.svg" alt="Core CI" /></a>
    <img src="https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white" alt="Python 3.12 or newer" />
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache%202.0-blue.svg" alt="Apache License 2.0" /></a>
  </p>
</div>

Raphael helps platform engineers investigate Kubernetes deployment failures. It
turns webhook events into evidence, diagnoses supported failure classes, and
coordinates reproduction and validation through [Ignis](https://github.com/AWaleed-Ahmed/Ignis),
which you run yourself. Validated changes can become draft pull requests;
uncertain or blocked cases produce an escalation report.

**v0.1 MVP scope.** Kubernetes deployment failure classes only (probe
mismatches, image-reference failures, missing configuration, policy blocks).
The fix is proposed by an LLM that runs in *your* Ignis connector with *your*
key (bring your own key: any OpenAI-compatible endpoint or a local model);
Raphael never stores the key. Local trained models are off. This is a free,
non-commercial personal project with no warranty: see [TERMS.md](TERMS.md),
[PRIVACY.md](PRIVACY.md) and [SECURITY.md](SECURITY.md).

The two projects have distinct jobs: Raphael owns diagnosis, patch policy and
GitHub delivery; Ignis runs the sandbox. Production stays read-only, and a human
reviews what ships. Publication defaults to dry-run.

## Use the hosted Raphael

The hosted instance runs on free tiers (Vercel and Supabase), so it can be slow
or change without notice. Setup takes four steps:

1. **Sign in** with GitHub at the hosted console.
2. **Install the Raphael GitHub App** on your account or org and select the
   repositories you want covered. Installing creates your tenant.
3. **Connect Ignis.** In the console, create a connector
   credential (shown once, stored hashed), then start your own
   [Ignis](https://github.com/AWaleed-Ahmed/Ignis) connector with that token and
   your LLM key. The key stays on your machine.
4. **First run.** A failed deploy on a selected repository reaches Raphael by
   webhook. The run appears in the console; Ignis reproduces the failure and
   tests a fix in a sandbox. Publishing defaults to dry-run, and any pull
   request is a draft for you to review. Raphael never merges.

Production access is read-only throughout. To run everything yourself instead,
see [Self-host](docs/self-host.md).

## Features

- **Failure intake:** GitHub App webhooks are the supported v1 path. Kubernetes,
  Prometheus Alertmanager, Datadog and CloudWatch adapters exist in the code
  but are not part of the qualified v1 scope.
- **Evidence and diagnosis:** deterministic analyzers for probe mismatches,
  image-reference failures, missing configuration and policy blocks.
- **Bounded repair:** allowlisted patch templates, retries within a budget,
  sandbox validation and structured refusal when evidence is insufficient.
- **Optional localization (not in v1):** source anchors, candidate ranking and
  scoped healthy-trace comparisons backed by Supabase. Off by default.
- **Operator tools:** run history, retry/escalate/feedback APIs, JSON, SQLite
  or Supabase run storage, GitHub sign-in, and a browser console that also has
  a demo-data mode.
- **Bring-your-own-key models:** the LLM runs in your Ignis connector with your
  key; Raphael never stores it. The older core-side
  [BYOK adapters](docs/byok-provider-guide.md) remain for self-hosters. Model
  suggestions remain subject to deterministic policy checks.

These are implemented paths, not a claim that every integration is qualified
for a customer deployment. Local trained inference and broader localization,
learning and partner acceptance have separate verification requirements.

## Demo

> Screenshot or GIF pending: capture the console's run detail and one validated
> repair or refusal. Label any capture made with demo data.

<!-- TODO: Add a real screenshot or GIF here after capturing and reviewing it. -->

You can try the console with local demo data:

```bash
cd frontend
npm ci
VITE_RAPHAEL_DEMO=1 npm run dev -- --hostname 127.0.0.1 --port 5173
```

Open [localhost:5173/console/](http://127.0.0.1:5173/console/); `/` serves the
landing page. Demo mode needs `VITE_RAPHAEL_DEMO=1` and no
`VITE_RAPHAEL_API_URL`. See the [console guide](frontend/README.md) for connecting to the
core through a local proxy.

## Tech stack

| Component | Technology |
| --- | --- |
| Diagnosis and repair graph | Python 3.12+, LangGraph |
| Core HTTP services | Starlette, Uvicorn, HTTPX |
| Data validation | JSON Schema, Pydantic, PyYAML |
| Persistence | JSON files, SQLite, or Supabase (hosted mode); optional Supabase catalog/telemetry |
| Operator console | Next.js, React, Tailwind; legacy Vite console for demo mode |
| Sandbox execution | Separate Rust [Ignis](https://github.com/AWaleed-Ahmed/Ignis) service |
| Tests | pytest, unittest and cross-repository process evaluations |

## Getting started

### Prerequisites

- Python 3.12+ with `venv` and pip.
- Git.
- For the optional console: Node.js 24.22.1 or newer 24.x and npm; select
  `frontend/.nvmrc` with `nvm install` and `nvm use` from `frontend/`.
- For a full sandbox pilot: a compatible Ignis build and its prerequisites.
  Follow the [pilot installation guide](docs/pilot-install.md) for the tested pair.

### Install

```bash
git clone https://github.com/AWaleed-Ahmed/Raphael.git
cd Raphael
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --require-hashes -r requirements-bootstrap.txt
python -m pip install -e agent -e dispatch
```

For an existing clone, start at the virtual-environment step from its root.
Commands below use Bash; Linux/WSL setup details are in [CONTRIBUTING.md](CONTRIBUTING.md).

### Run the recorded-data smoke

This exercises the agent graph without a cluster, provider key or Supabase
project. Sandbox responses are recorded fixtures, and publication is simulated.

```bash
export RAPHAEL_PARTNER_MODE=dry_run
export RAPHAEL_PUBLISH_MODE=dry_run
export RAPHAEL_MODEL_ENABLED=0
export RAPHAEL_LLM_DIAGNOSIS=0
export RAPHAEL_LLM_PATCH=0
export RAPHAEL_LEARNING=0
python -m raphael_agent.scripts.smoke --sandbox-mode recorded_stub
```

The included probe-mismatch fixture should finish with
`status=success_draft_pr_ready` and `terminal_reason=draft_pr_dry_run`.
The printed compare URL is a simulated publication, not an opened pull request.

### Start the core

With the environment above still active, run from the repository root:

```bash
export RAPHAEL_AGENT_LISTEN=127.0.0.1:8091
python run.py
```

`run.py` serves the agent and dispatch routes together, sharing one orchestrator.
Starting this process alone does not start a sandbox executor. Use the
[pilot installation guide](docs/pilot-install.md) to configure the Ignis connector,
dispatch tokens, persistence and webhook-to-dispatch bridge.

The pilot guide names a specific release pair. Check this checkout's
[`CONTRACTS_VERSION`](CONTRACTS_VERSION) before following release-specific commands;
an older branch may carry a different pin.

## Usage

In another terminal, inspect the local core:

```bash
curl --fail http://127.0.0.1:8091/health
curl --fail http://127.0.0.1:8091/v1/runs
curl --fail http://127.0.0.1:8091/v1/metrics
```

The interface permits unauthenticated loopback requests only when
`RAPHAEL_INTERFACE_TOKEN` is unset. Configuring it requires a matching bearer
token; see [interface authentication](interface/prd-i0-api.md).

<details>
<summary>Tests, console builds and process evaluations</summary>

Run the Python suites from the repository root with the virtual environment active:

```bash
python -m pip install 'setuptools>=68' wheel
python -m pip install -e 'agent[local-inference]' -e dispatch 'cryptography>=43.0'
export RAPHAEL_ALLOW_INSECURE_LOCAL=1   # tests only, never on a server
(cd agent && python -m pytest -q)
(cd dispatch && python -m pytest -q)
python -m unittest evals.test_run_evals
```

Some tests require a configured controller or external dependencies; inspect
skips and environment requirements before treating results as live proof.

Build the console:

```bash
cd frontend
npm ci
npm run build
```

The build is written to `frontend/dist/`. For real-process evaluations with an
Ignis binary, follow [evals/README.md](evals/README.md). Those scenarios clone
pinned fixture repositories and are separate from the offline smoke.

</details>

## Project structure

```text
Raphael/
├── run.py             # Combined agent and dispatch entry point
├── agent/             # Graph, intake, diagnosis, localization and delivery
├── dispatch/          # Tenant job queue and connector protocol orchestration
├── contracts/         # Agent schemas and pinned Ignis contract snapshot
├── frontend/          # Vite operator console and brand assets
├── supabase/          # Catalog/telemetry migrations and setup guide
├── evals/             # Versioned scenarios and scoring
├── e2e/               # Cross-repository process and kind checks
└── docs/              # Pilot setup, acceptance evidence and operating notes
```

The active sandbox executor lives in Ignis, rather than Raphael's historical
`sandbox/` directory. Contract synchronization is handled by
[`tools/sync-sandbox-contracts.ps1`](tools/sync-sandbox-contracts.ps1).

## Configuration

The Python services read exported environment variables; they do not
automatically load `.env`. The supplied [`.env.example`](.env.example) covers
optional Supabase configuration. Vite loads its own frontend environment.

| Variable | Purpose |
| --- | --- |
| `RAPHAEL_AGENT_LISTEN` | Combined core address; defaults to `127.0.0.1:8091` |
| `RAPHAEL_AGENT_DATA_DIR` | Run-state directory; defaults to `.raphael-agent-data` |
| `RAPHAEL_AGENT_STORE` | `json` by default, or `sqlite` |
| `RAPHAEL_SANDBOX_URL` | External Ignis controller URL |
| `RAPHAEL_DISPATCH_BRIDGE_ENABLED` | Set to `1` to route supported intake into dispatch |
| `RAPHAEL_DISPATCH_TOKENS` | JSON bearer-to-tenant/role mapping for producers and connectors |
| `RAPHAEL_PARTNER_MODE`, `RAPHAEL_PUBLISH_MODE` | Delivery controls; use `dry_run` for local evaluation |
| `RAPHAEL_MODEL_ENABLED`, `RAPHAEL_LEARNING` | Keep `0` unless deliberately qualifying those paths |
| `RAPHAEL_LLM_DIAGNOSIS`, `RAPHAEL_LLM_PATCH` | Opt in to external model assistance |
| `RAPHAEL_LLM_PROVIDER`, `RAPHAEL_LLM_API_KEY`, `RAPHAEL_LLM_MODEL` | Provider, backend credential and optional pinned model |
| `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` or `SUPABASE_SECRET_KEY` | Optional backend catalog/telemetry access |
| `VITE_RAPHAEL_API_URL` | Console API base, for example `/api` |
| `VITE_RAPHAEL_DEMO` | Set to `1`, with no API base, to show sample data in local development |

See [agent configuration](agent/README.md), [Supabase setup](supabase/README.md)
and the [pilot guide](docs/pilot-install.md) for authentication and complete profiles.
Keep backend credentials out of browser bundles. Live GitHub publication needs
separate credentials and policy configuration; setting one publish flag is insufficient.

Deploying to Vercel and Supabase: follow [docs/deploy-vercel.md](docs/deploy-vercel.md).

## Local model qualification

Local inference is **not part of the v1 MVP** and stays off; this section
records earlier qualification work. Measured on **251 source-linked public fixture inputs** through production graph
nodes and the production gateway, plus an actual compiled graph control. Local
inference remains **off by default**. The detailed [graph qualification report](docs/model-graph-qualification-65.md)
records inputs, outputs, artifact identities, timing methodology, safety gates and
separate live-environment evidence, including a passed model-enabled kind repair
with partial sandbox fidelity. These figures are fixture results, not
production accuracy or a rollout approval.

| Capability | Fixture result and limits | Learned / rule paths | Warm median / p95 |
| --- | --- | --- | --- |
| Failure classification | 40/40 emitted classifications match (100%); 40/50 overall (80%); 10 image-policy stops | 40 / 40 | 1.09 / 1.47 ms |
| Candidate ranking | 37/50 top-1 fix-file matches (74%); gateway projection of benchmark candidates | 50 / 0 | 1.00 / 1.11 ms |
| Incident similarity | 44/50 top-1 class matches (88%); queries overlap the owned fixture index | 50 / 0 | 3.16 / 3.52 ms |
| Trace anomaly | 38/50 fault-window matches (76%); weak per-trace labels | 50 / 15 | 2.09 / 2.17 ms |
| Patch selection | 12/50 safe-template hypothesis matches (24%); 41/51 outputs, 22 refusals; not repair accuracy | 1 / 40 | 0.66 / 0.69 ms |

[Hosted CI](https://github.com/AWaleed-Ahmed/Raphael/actions/runs/40354545306) supplies
the shown latency values (Linux, Python 3.12.15). Latency is for the measured warm
node/adapter call, including local catalog HTTP
where applicable. Rule paths can overlap final refusals. Effective overrides and abstentions are
reported separately; learned
execution does not mean the learned answer determined the final decision.

## Self-host

You can run the core and console yourself, locally or on your own Vercel and
Supabase projects. See [docs/self-host.md](docs/self-host.md).

## Roadmap

The [release milestones](docs/release-milestones-2026-10-18.md) track acceptance
beyond the existing implementation: live baseline qualification, measured
localization/calibration, learning evidence and partner-pilot acceptance.
See the [PRD](prd.md) for requirements and [handoff](handoff.md) for current evidence.

## Contributing

New here? [CONTRIBUTING.md](CONTRIBUTING.md) takes you from a fork to passing
tests. Most issues need no Kubernetes cluster and no API key. A
[good first issue](https://github.com/AWaleed-Ahmed/Raphael/labels/good%20first%20issue)
is the best place to start: comment on it to claim it.

### Social Winter of Code

Raphael is getting ready for [Social Winter of Code 2027](https://www.swoc.in)
and is not a listed project yet. Issues prepared for it are labelled
[`SWoC27`](https://github.com/AWaleed-Ahmed/Raphael/labels/SWoC27), with `Easy`,
`Medium` or `Hard` for the difficulty. See
[how scoring labels work](CONTRIBUTING.md#social-winter-of-code).

## License

[Apache License 2.0](LICENSE).

## Author

[AWaleed-Ahmed](https://github.com/AWaleed-Ahmed)

## Contributors

| Contributor | Role |
| --- | --- |
| [AmazingDude](https://github.com/AmazingDude) | Core contributor and maintainer |
