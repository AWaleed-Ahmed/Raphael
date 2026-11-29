# Raphael/Ignis E2E Harness

End-to-end verification that Raphael's dispatch orchestrator and Ignis's
controller+connector binary interoperate over the real HTTP wire protocol.

This harness lives entirely in `raphael/e2e/` and treats Ignis as an external
binary. It never edits or imports files from the public Ignis repository.

## Prerequisites

- Python 3.12+ with the dispatch venv (`~/venvs/raphael-dispatch` in WSL2)
- Ignis release binary (`cargo build --release --locked` in the Ignis checkout)
- Network access to clone `https://github.com/AmazingDude/raphael-e2e-fixture.git`

## Configuration

| Variable | Default | Description |
|---|---|---|
| `E2E_IGNIS_BIN` | *(required)* | Absolute path to `raphael-sandbox-controller` binary |
| `E2E_CLONE_URL` | `https://github.com/AmazingDude/raphael-e2e-fixture.git` | Test fixture repo |
| `E2E_COMMIT_SHA` | `681f137...` | Fixture commit with probe port mismatch |
| `RAPHAEL_MAX_PATCH_ATTEMPTS` | `2` | Patch budget for escalation scenario |
| `E2E_LEASE_TTL_SECONDS` | `60` | Job lease TTL |

## Scenarios

1. **Success** (`e2e-success-*`): Job reaches `fix_finalized`. Asserts Ignis
   called `destroy_sandbox` and removed its cloned workspace from disk.

2. **Escalation** (`e2e-fail-validation-*`): Patches redeploy the original
   broken YAML, so `signature_absent` validation fails every attempt. Asserts
   escalation after exactly `RAPHAEL_MAX_PATCH_ATTEMPTS` patch deploys.

3. **Restart**: Kills the Ignis process mid-job (after `create_sandbox` but
   before terminal), restarts it, and observes whether the job resumes or
   gets terminalized via lease expiry. Reports actual timing.

## Run (WSL2)

```bash
export E2E_IGNIS_BIN="$HOME/ignis-wsl/controller/target/release/raphael-sandbox-controller"
~/venvs/raphael-dispatch/bin/python e2e/run_e2e.py
```

## Two harnesses, different purposes

This directory contains two distinct test runners. Pick the right one:

| Harness | Script | Hooks | What it proves |
|---|---|---|---|
| **Wire-protocol interop** | `run_e2e.py` | Deterministic mocks | Dispatch↔Ignis HTTP loop works end-to-end: envelope validation, state machine transitions, lease handling, process restart with sandbox_id continuity. Fast, repeatable, no external dependencies beyond the fixture repo. |
| **Real agent hooks** | `run_real_job.py` | Production defaults (`node_diagnose`, `node_localize`, `node_patch`, `node_publish_or_escalate`) | The actual diagnosis/patch/publish logic produces correct output when fed real manifest content via `rendered_files`. Slower, exercises the full agent pipeline including deterministic analyzers and template-based patch generation. Publish runs in dry_run (no GitHub token set). |

The wire-protocol harness uses mock hooks that return predetermined responses — it validates the plumbing. The real-hooks harness uses production agent code with no overrides — it validates that the plumbing carries useful data through to the actual fix logic. Both are needed; neither substitutes for the other.

### Real-hooks runner

```bash
export E2E_IGNIS_BIN="$HOME/ignis-wsl/controller/target/release/raphael-sandbox-controller"
~/venvs/raphael-dispatch/bin/python e2e/run_real_job.py
```

Requires the Ignis binary built from a commit that includes `contracts-v1.1.0`
(`rendered_files` in deploy_revision response). Safety: asserts no
`RAPHAEL_GITHUB_TOKEN` or `GITHUB_TOKEN` is set before running; publish
defaults to dry_run.

## Shared CI runtime reference

All three cross-repository jobs depend on `resolve-ignis` and use its one output.
The default comes from root `CONTRACTS_VERSION`; `workflow_dispatch.ignis_ref` or
an Ignis repository-dispatch payload may supply a contract tag or full40-character
commit SHA. Mutable branches and short SHAs are rejected. The selected ref is
logged. Obsolete branch-name overrides have been removed. The wire scenario runs
with lease30s and diagnosis35s; real-hook/eval controls retain their own timing.
Core CI runs the workflow/ref, evaluator, wire and kind-proof assertions.

## Structural Secret controls (#30)

`python e2e/run_secret_coverage_evals.py` reuses the real-hooks evaluator for two owned local Git fixtures: required-missing refusal and covered probe repair. Configure E2E_IGNIS_BIN and RAPHAEL_FIXTURES_DIR for the matching controller/fixture checkout. These controls use mock Kubernetes; their source SHA and outcomes are retained under ignored `e2e/secret-coverage-out/`.

The real-kind remediation probe case also selects payments-test and requires complete covered Secret-reference metadata before allowing the probe-only repair to finalize. It independently observes the repaired Pod Ready. This complements the six Secret-fixture consumption/refusal controls.

`python e2e/run_fix_loop_e2e.py` (phase 3b) runs one job with `RAPHAEL_FIX_LOOP=connector` against a mock OpenAI-compatible model. Core sends a single `propose_and_validate` action, and the pinned Ignis connector proposes, deploys and validates locally. The runner asserts the job reaches `fix_finalized`, core sent no patch bytes and issued no step-by-step deploy or validation, and the persisted run holds no patch content. It needs `E2E_IGNIS_BIN` built from `contracts-v1.6.1` or later.
