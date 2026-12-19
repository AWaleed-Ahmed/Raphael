"""Whole-pipeline end to end in Vercel mode.

signed GitHub webhook (HMAC) -> core ingest (api/index.py, RAPHAEL_RUNTIME=vercel, all state
in Postgres) -> dispatch job -> a real Ignis connector polling core over HTTP -> sandbox
reproduce, fix and validate -> result -> core re-check -> encrypted final patch -> publish.

Real: core (the production ASGI entry point), Postgres, the Ignis binary, the sandbox
(a mock cluster by default, a real kind cluster with E2E_CLUSTER_BACKEND=kind), git clone,
webhook signing, GitHub App JWT signing, diagnosis/localization/validation hooks.
Faked: the model behind the connector's fix loop (a scripted OpenAI-compatible server,
as in run_fix_loop_e2e.py) and api.github.com (a recording fake, e2e/fake_github.py).

    E2E_IGNIS_BIN=/path/to/raphael-sandbox-controller python e2e/run_vercel_pipeline_e2e.py

Database: RAPHAEL_TEST_DATABASE_URL (migrated Postgres, e.g. `supabase db start`), else an
embedded Postgres via e2e/local_postgres.py (pip install pgserver).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

E2E = Path(__file__).resolve().parent
ROOT = E2E.parent
sys.path[:0] = [str(ROOT), str(E2E), str(ROOT / "agent"), str(ROOT / "dispatch")]

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402

from fake_github import INSTALLATION_TOKEN, FakeGitHub  # noqa: E402
from run_fix_loop_e2e import FIXED_LINE, MockModel, trace_messages  # noqa: E402
from run_real_job import cluster_settings, find_terminal, trace_records, wait_ready  # noqa: E402

TENANT = "tenant-pipeline-e2e"
INSTALLATION_ID = 424242
APP_ID = "123456"
REPO = "raphael/demo"
WEBHOOK_SECRET = uuid.uuid4().hex
CRON_SECRET = uuid.uuid4().hex
TABLES = ("runs", "decisions", "raw_events", "events", "kv", "final_patches", "connectors", "session_access",
          "sessions", "oauth_states", "users", "tenant_repos", "tenants")


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def post(url, body: bytes, headers):
    request = Request(url, data=body, method="POST", headers=headers)
    try:
        with urlopen(request, timeout=30) as response:
            return response.status, json.load(response)
    except HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def signed_webhook(core, payload, secret=WEBHOOK_SECRET, delivery=None):
    body = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json", "X-GitHub-Event": "workflow_run",
               "X-GitHub-Delivery": delivery or uuid.uuid4().hex}
    if secret:
        headers["X-Hub-Signature-256"] = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return post(f"{core}/v1/webhooks/github", body, headers)


def commit_fixture(source: Path, destination: Path) -> str:
    shutil.copytree(source, destination)
    for args in (["git", "init", "-q"], ["git", "add", "."],
                 ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "fixture"]):
        subprocess.run(args, cwd=destination, check=True, capture_output=True)
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=destination, text=True).strip()


def database() -> tuple[str, object | None]:
    url = os.environ.get("RAPHAEL_TEST_DATABASE_URL", "").strip()
    if url:
        return url, None
    import local_postgres
    server = local_postgres.start(Path(tempfile.mkdtemp(prefix="raphael-e2e-pg-")))
    local_postgres.apply_migrations(server)
    return server.get_uri(), server


def main() -> int:
    ignis_bin = os.environ.get("E2E_IGNIS_BIN", "")
    if not ignis_bin:
        print("ERROR: set E2E_IGNIS_BIN to the raphael-sandbox-controller binary")
        return 1
    for name in ("GITHUB_TOKEN", "RAPHAEL_GITHUB_TOKEN"):
        assert not os.environ.get(name), f"{name} must not be set: this run publishes only to the fake GitHub"
    backend, kube_context = cluster_settings()
    out = Path(os.environ.get("E2E_PIPELINE_OUT", str(E2E / "vercel-pipeline-out")))
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    work = Path(tempfile.mkdtemp(prefix="raphael-pipeline-"))
    processes: list[subprocess.Popen] = []
    db_url, embedded = database()
    import psycopg
    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute("TRUNCATE " + ", ".join(f"raphael_core.{t}" for t in TABLES) + " RESTART IDENTITY CASCADE")

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    github = FakeGitHub(key.public_key(), APP_ID, str(INSTALLATION_ID), REPO)
    model_server = ThreadingHTTPServer(("127.0.0.1", 0), MockModel)
    threading.Thread(target=model_server.serve_forever, daemon=True).start()
    # Core rebuilds the clone URL from the authenticated repo name (https://github.com/<owner>/<name>.git),
    # never from the payload. git's own url.insteadOf rewrite sends that to a local fixture repository,
    # so Ignis performs a real git fetch of the exact commit without touching the network.
    (work / "gh/raphael").mkdir(parents=True)
    sha = commit_fixture(ROOT / "e2e/fixtures/kind-remediation/probe", work / "gh/raphael/demo.git")
    data_dir = work / "read-only-data"
    data_dir.mkdir()
    data_dir.chmod(0o500)  # Vercel's function filesystem: nothing may be written under it

    core_port, ignis_port = free_port(), free_port()
    core_url = f"http://127.0.0.1:{core_port}"
    trace = out / "trace.jsonl"
    core_env = {
        **os.environ,
        "RAPHAEL_RUNTIME": "vercel", "RAPHAEL_AGENT_STORE": "supabase", "RAPHAEL_IDENTITY_STORE": "supabase",
        "RAPHAEL_DISPATCH_STATE": "supabase", "RAPHAEL_DATABASE_URL": db_url, "RAPHAEL_AUTH_SOURCE": "db",
        "RAPHAEL_DISPATCH_BRIDGE_ENABLED": "1", "RAPHAEL_FIX_LOOP": "connector",
        "RAPHAEL_PATCH_ENCRYPTION_KEY": __import__("base64").b64encode(os.urandom(32)).decode(),
        "RAPHAEL_GITHUB_WEBHOOK_SECRET": WEBHOOK_SECRET, "CRON_SECRET": CRON_SECRET,
        # The production profile (RAPHAEL_AUTH_SOURCE=db) refuses to start without a signing secret.
        "RAPHAEL_WEBHOOK_TOKEN_SECRET": uuid.uuid4().hex + uuid.uuid4().hex,
        # The global installation id is a deliberately wrong legacy fallback: publishing must use the tenant's own.
        "RAPHAEL_GITHUB_APP_ID": APP_ID, "RAPHAEL_GITHUB_INSTALLATION_ID": "1",
        "RAPHAEL_GITHUB_APP_PRIVATE_KEY": pem, "RAPHAEL_GITHUB_API_BASE": github.url,
        # Live publish to the fake GitHub, exactly the production allow-list path.
        "RAPHAEL_PARTNER_MODE": "allowlist", "RAPHAEL_PUBLISH_MODE": "live",
        "RAPHAEL_LIVE_PUBLISH_FAILURE_CLASSES": "probe_misconfiguration",
        "RAPHAEL_INGEST_COOLDOWN_SECONDS": "0", "RAPHAEL_INGEST_MAX_CONCURRENT_RUNS": "10",
        "RAPHAEL_BRIDGE_DEFAULT_FILE_PATH": "deploy/manifests/app.yaml",
        "RAPHAEL_AGENT_DATA_DIR": str(data_dir / "data"), "RAPHAEL_LLM_DIAGNOSIS": "0", "RAPHAEL_LLM_PATCH": "0",
        "RAPHAEL_MODEL_ENABLED": "0", "RAPHAEL_LEARNING": "0", "RAPHAEL_SECRET_FIXTURE_SET": "payments-test",
        "RAPHAEL_MAX_WALL_SECONDS": "600", "E2E_TRACE_FILE": str(trace), "CORE_PORT": str(core_port),
        "PYTHONPATH": os.pathsep.join([str(ROOT), str(ROOT / "agent"), str(ROOT / "dispatch")]),
    }
    core_env.pop("RAPHAEL_ALLOW_INSECURE_LOCAL", None)
    for name in ("RAPHAEL_INTERFACE_TOKEN", "RAPHAEL_INTERFACE_TOKENS", "RAPHAEL_DISPATCH_TOKENS", "RAPHAEL_GITHUB_INSTALLATIONS"):
        core_env.pop(name, None)

    failures: list[str] = []
    try:
        # Onboard like production would after the Installation webhook: a tenant, its repo, a connector token.
        os.environ.update({k: core_env[k] for k in ("RAPHAEL_DATABASE_URL", "RAPHAEL_IDENTITY_STORE", "RAPHAEL_AGENT_DATA_DIR")})
        from raphael_agent.identity import open_identity_store
        identity = open_identity_store()
        identity.upsert_tenant(TENANT, installation_id=INSTALLATION_ID, github_account_id=9001, github_login="raphael",
                               account_type="Organization")
        identity.set_tenant_repos(TENANT, [REPO])
        _, connector_token = identity.create_connector(TENANT, label="pipeline e2e")

        core_log = (out / "core.log").open("w")
        processes.append(subprocess.Popen([sys.executable, str(E2E / "vercel_core_launcher.py")], cwd=ROOT, env=core_env,
                                          stdout=core_log, stderr=subprocess.STDOUT))
        wait_ready(core_url)
        print(f"core up on {core_url} (api/index.py, RAPHAEL_RUNTIME=vercel, database {'embedded' if embedded else 'external'})")

        ignis_env = {
            **os.environ, "RAPHAEL_CLUSTER_BACKEND": backend, "RAPHAEL_LISTEN": f"127.0.0.1:{ignis_port}",
            "RAPHAEL_CONNECTOR_DISPATCH_URL": core_url, "RAPHAEL_CONNECTOR_CONTROLLER_URL": f"http://127.0.0.1:{ignis_port}",
            "RAPHAEL_CONNECTOR_POLL_INTERVAL_MS": "200", "RAPHAEL_CONNECTOR_TENANT_ID": TENANT,
            "RAPHAEL_CONNECTOR_TOKEN": connector_token, "RAPHAEL_CONNECTOR_HTTP_TIMEOUT_SECONDS": "240",
            "RAPHAEL_CONNECTOR_LLM_BASE_URL": f"http://127.0.0.1:{model_server.server_address[1]}/v1",
            "RAPHAEL_CONNECTOR_LLM_MODEL": "scripted-model",
            "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"url.{(work / 'gh').as_uri()}/.insteadOf",
            "GIT_CONFIG_VALUE_0": "https://github.com/",
        }
        ignis_env.pop("RAPHAEL_CONNECTOR_LLM_API_KEY", None)
        ignis_env.pop("RAPHAEL_KUBE_CONTEXT", None)
        if kube_context:
            ignis_env["RAPHAEL_KUBE_CONTEXT"] = kube_context
        ignis_log = (out / "ignis.log").open("w")
        processes.append(subprocess.Popen([ignis_bin], env=ignis_env, stdout=ignis_log, stderr=subprocess.STDOUT))
        wait_ready(f"http://127.0.0.1:{ignis_port}")
        print(f"Ignis connector up (cluster backend: {backend})")

        payload = json.loads((ROOT / "agent/fixtures/github_workflow_run_failure.json").read_text())
        payload["installation"] = {"id": INSTALLATION_ID}
        payload["workflow_run"]["head_sha"] = sha

        # Negative controls first: the webhook door is closed to unsigned and wrongly signed calls.
        status, _ = signed_webhook(core_url, payload, secret=None)
        if status != 401:
            failures.append(f"unsigned webhook answered {status}, expected 401")
        status, _ = signed_webhook(core_url, payload, secret="not-the-secret")
        if status != 401:
            failures.append(f"wrongly signed webhook answered {status}, expected 401")

        started = time.time()
        status, accepted = signed_webhook(core_url, payload)
        job_id = accepted.get("dispatch_job_id")
        print(f"signed webhook -> {status}, dispatch_job_id={job_id}")
        if status != 202 or not job_id:
            print(f"FAIL: webhook not accepted: {status} {accepted}")
            return 1

        deadline = time.time() + int(os.environ.get("E2E_REAL_TIMEOUT_SECONDS", "300"))
        terminal = None
        while time.time() < deadline and not terminal:
            terminal = find_terminal(trace_records(trace), job_id)
            time.sleep(1)
        elapsed = time.time() - started
        if not terminal:
            print(f"FAIL: no terminal envelope after {elapsed:.0f}s; see {out}")
            (out / "github-requests.json").write_text(json.dumps(github.requests, indent=2))
            with psycopg.connect(db_url, autocommit=True) as conn:
                for row in conn.execute("select run_id, status, payload from raphael_core.runs").fetchall():
                    (out / f"run-{row[0][:12]}.json").write_text(json.dumps(row[2], indent=2, default=str))
            return 1
        final_status = terminal["payload"]["final_status"]
        print(f"[{elapsed:.1f}s] terminal: final_status={final_status}")

        # --- assertions: what really happened ---
        messages = trace_messages(trace, job_id)
        verbs = list(dict.fromkeys(m["payload"]["verb"] for d, m in messages if d == "response" and m.get("kind") == "action"))
        print(f"core actions to the connector: {verbs}")
        if final_status != "fix_finalized":
            failures.append(f"final_status={final_status}")
        for needed in ("create_sandbox", "propose_and_validate"):
            if needed not in verbs:
                failures.append(f"connector never received {needed}")
        loops = [m for d, m in messages if d == "response" and m.get("kind") == "action" and m["payload"]["verb"] == "propose_and_validate"]
        if loops and '"content"' in json.dumps(loops[0]["payload"]["args"]):
            failures.append("core sent patch bytes to the connector")
        if not MockModel.requests:
            failures.append("the connector never called the model")

        # Publish: the fake GitHub saw a real App-authenticated draft PR carrying the fix.
        exchanges = [r for r in github.requests if r["path"].endswith("/access_tokens")]
        if not exchanges or exchanges[0]["status"] != 201:
            failures.append(f"installation-token exchange: {[r.get('status') for r in exchanges]}")
        if {r["path"] for r in exchanges} != {f"/app/installations/{INSTALLATION_ID}/access_tokens"}:
            failures.append(f"token minted for the wrong installation: {[r['path'] for r in exchanges]}")
        branch_files = {k: v for k, v in github.files.items() if k[0] == "deploy/manifests/app.yaml"}
        fixed = [v for v in branch_files.values() if FIXED_LINE.strip() in v and "port: 9090" not in v]
        if not fixed:
            failures.append(f"fake GitHub received no fixed manifest: {list(branch_files)}")
        if len(github.pulls) != 1 or github.pulls[0]["draft"] is not True:
            failures.append(f"expected one draft PR, saw {github.pulls}")
        unauthorised = [r for r in github.requests if r.get("status") == 401]
        if unauthorised:
            failures.append(f"{len(unauthorised)} GitHub call(s) were unauthenticated")
        (out / "github-requests.json").write_text(json.dumps(github.requests, indent=2))

        # State: in Postgres, encrypted, and nothing on disk.
        with psycopg.connect(db_url, autocommit=True) as conn:
            runs = conn.execute("select run_id, status, payload from raphael_core.runs").fetchall()
            patches = conn.execute("select run_id, ciphertext from raphael_core.final_patches").fetchall()
        print(f"runs in Postgres: {[(r[0][:8], r[1]) for r in runs]}; encrypted patches: {len(patches)}")
        for row in runs:
            (out / f"run-{row[0][:12]}.json").write_text(json.dumps(row[2], indent=2, default=str))
        if not runs:
            failures.append("no run was persisted to Postgres")
        # One run per incident: the webhook's ingest record is closed and linked to the dispatch job run,
        # and the console's list shows only the job run.
        ingest = [r for r in runs if r[0].startswith("ghw-")]
        if len(ingest) != 1 or ingest[0][2].get("superseded_by") != job_id or ingest[0][1] == "pending":
            failures.append(f"ingest record not handed to the job run: {[(r[0], r[1], r[2].get('superseded_by')) for r in ingest]}")
        job_runs = [r for r in runs if r[0] == job_id]
        if len(job_runs) != 1 or job_runs[0][2].get("incident_run_id") != (ingest[0][0] if ingest else None):
            failures.append("job run does not point back at its ingest record")
        session = identity.create_session(7, "pipeline-e2e", {TENANT: "reader"})
        listed = json.load(urlopen(Request(f"{core_url}/v1/runs", headers={"Authorization": f"Bearer {session}"}), timeout=15))
        if [r["run_id"] for r in listed["runs"]] != [job_id]:
            failures.append(f"console list is not one run per incident: {[(r['run_id'], r['status']) for r in listed['runs']]}")
        if not patches:
            failures.append("no encrypted final patch row")
        for _, ciphertext in patches:
            if b"readinessProbe" in bytes(ciphertext) or b"port: 8080" in bytes(ciphertext):
                failures.append("final patch is stored in plaintext")
        # (The fixture's liveness probe already says "port: 8080", so look for patch files, not the line.)
        if any(f.get("content") for r in runs for p in r[2].get("candidate_patches") or [] for f in p.get("files") or []):
            failures.append("a run row holds patch bytes")
        data_dir.chmod(0o700)
        if list(data_dir.iterdir()):
            failures.append(f"core wrote to the data directory: {list(data_dir.iterdir())}")
        keepalive = urlopen(Request(f"{core_url}/v1/internal/keepalive", headers={"Authorization": f"Bearer {CRON_SECRET}"}), timeout=15)
        if keepalive.status != 200:
            failures.append("keep-alive failed")

        summary = {"final_status": final_status, "elapsed_seconds": round(elapsed, 1), "backend": backend,
                   "actions": verbs, "model_requests": len(MockModel.requests), "pull_requests": github.pulls,
                   "github_calls": [f"{r['method']} {r['path']} -> {r.get('status')}" for r in github.requests],
                   "runs": [(r[0], r[1]) for r in runs], "failures": failures}
        (out / "summary.json").write_text(json.dumps(summary, indent=2))
        if failures:
            print("FAIL: " + "; ".join(failures))
            return 1
        print(f"PASS: webhook -> core -> Ignis ({backend}) -> publish in {elapsed:.0f}s; draft PR "
              f"{github.pulls[0]['html_url']} on the fake GitHub; {len(github.requests)} GitHub calls recorded")
        return 0
    finally:
        for process in processes:
            process.terminate()
        for process in processes:
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
        github.close()
        model_server.shutdown()
        data_dir.chmod(0o700)
        shutil.rmtree(work, ignore_errors=True)
        if embedded is not None:
            embedded.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
