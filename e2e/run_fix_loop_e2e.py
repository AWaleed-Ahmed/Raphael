"""Phase 3b end to end: core issues one propose_and_validate; Ignis runs the loop locally.

Reuses run_real_job.py (real dispatch with production hooks, real Ignis controller
and connector on the mock backend) and adds a mock OpenAI-compatible model that the
connector calls. Asserts that:

- core sent exactly one fix action, ``propose_and_validate``, with no patch bytes;
- every deploy and validation happened inside the connector, not as core actions;
- the connector returned a validated patch and the job reached ``fix_finalized``;
- the model saw the fixture's numbered lines, and the persisted run holds no patch bytes.

Requires E2E_IGNIS_BIN (an Ignis build at contracts-v1.6.1 or later).
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

E2E = Path(__file__).resolve().parent
ROOT = E2E.parent
FIXED_LINE = "              port: 8080"


class MockModel(BaseHTTPRequestHandler):
    """Fixes the fixture's readiness port from the numbered window, like a model would."""

    requests: list[dict] = []

    def do_POST(self):  # noqa: N802 - http.server API
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        MockModel.requests.append({"path": self.path, "authorization": self.headers.get("Authorization"), "body": body})
        user = body["messages"][1]["content"]
        file_match = re.search(r"^FILE (\S+) \(lines", user, re.M)
        port_line = None
        in_probe = False
        for number, text in re.findall(r"^\s*(\d+)\| (.*)$", user, re.M):
            in_probe = in_probe or "readinessProbe:" in text
            if in_probe and re.match(r"\s*port:\s*\d+", text):
                port_line = int(number)
                break
        if file_match and port_line:
            answer = {"status": "proposed", "summary": "Point the readiness probe at containerPort 8080",
                      "edits": [{"path": file_match.group(1), "start_line": port_line, "end_line": port_line,
                                 "replacement": FIXED_LINE}]}
        else:
            answer = {"status": "declined", "summary": "readiness probe port not found", "edits": []}
        reply = json.dumps({"choices": [{"message": {"content": json.dumps(answer)}}],
                            "usage": {"prompt_tokens": 200, "completion_tokens": 40}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)

    def log_message(self, *_):
        pass


def trace_messages(trace: Path, job_id: str):
    """(direction, message) pairs from the dispatch trace for this job."""
    out = []
    for line in trace.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        for direction in ("request", "response"):
            text = record[direction].get("body") or ""
            if job_id not in text:
                continue
            try:
                body = json.loads(text)
            except ValueError:
                continue
            for message in body.get("messages") or ([body] if body.get("kind") else []):
                out.append((direction, message))
    return out


def main() -> int:
    server = ThreadingHTTPServer(("127.0.0.1", 0), MockModel)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    out = Path(tempfile.mkdtemp(prefix="raphael-fix-loop-"))
    result_file = out / "result.json"
    trace = E2E / "fix-loop-trace.jsonl"
    os.environ.update({
        "RAPHAEL_FIX_LOOP": "connector",
        "RAPHAEL_CONNECTOR_LLM_BASE_URL": f"http://127.0.0.1:{server.server_address[1]}/v1",
        "RAPHAEL_CONNECTOR_LLM_MODEL": "mock-reasoning-model",
        "E2E_REAL_NARROWED_LOCATION": "deploy/manifests/app.yaml",
        "E2E_REAL_RESULT_FILE": str(result_file),
        "E2E_TRACE_FILE": str(trace),
        "E2E_REAL_DISPATCH_LOG": str(E2E / "fix-loop-dispatch.log"),
        "E2E_REAL_IGNIS_LOG": str(E2E / "fix-loop-ignis.log"),
        "E2E_REAL_TIMEOUT_SECONDS": os.environ.get("E2E_REAL_TIMEOUT_SECONDS", "300"),
    })
    os.environ.pop("RAPHAEL_CONNECTOR_LLM_API_KEY", None)
    sys.path.insert(0, str(E2E))
    import run_real_job  # noqa: E402 - reads the environment above at import

    try:
        code = run_real_job.main()
    finally:
        server.shutdown()
    if code != 0:
        print("FAIL: real job did not reach a terminal state")
        return 1
    result = json.loads(result_file.read_text(encoding="utf-8"))
    job_id = result["job_id"]
    messages = trace_messages(trace, job_id)
    actions = [m["payload"]["verb"] for d, m in messages if d == "response" and m.get("kind") == "action"]
    loops = [m for d, m in messages if d == "response" and m.get("kind") == "action" and m["payload"]["verb"] == "propose_and_validate"]
    loop_results = [m for d, m in messages if d == "request" and m.get("kind") == "result"
                    and m.get("payload", {}).get("verb") == "propose_and_validate"]
    failures = []
    unique_actions = list(dict.fromkeys(actions))
    print(f"core actions: {unique_actions}")
    if result.get("final_status") != "fix_finalized":
        failures.append(f"final_status={result.get('final_status')}")
    if len({m['payload']['action_id'] for m in loops}) != 1:
        failures.append(f"expected one propose_and_validate action, saw {len(loops)}")
    elif '"content"' in json.dumps(loops[0]["payload"]["args"]):
        failures.append("core sent patch bytes in propose_and_validate")
    after_loop = unique_actions[unique_actions.index("propose_and_validate") + 1:] if "propose_and_validate" in unique_actions else []
    if any(verb in {"deploy_revision", "run_validation"} for verb in after_loop):
        failures.append(f"core issued step actions after the loop: {after_loop}")
    loop_status = [r["payload"].get("result", {}).get("status") for r in loop_results]
    if "validated" not in loop_status:
        failures.append(f"loop result statuses: {loop_status}")
    elif "rendered_files" in json.dumps(loop_results[-1]["payload"]["result"]["final"]["deploy"]):
        failures.append("connector returned rendered manifests")
    if not MockModel.requests:
        failures.append("the connector never called the model")
    elif MockModel.requests[0]["authorization"] is not None:
        failures.append("a keyless local model received an Authorization header")
    elif "readinessProbe" not in MockModel.requests[0]["body"]["messages"][1]["content"]:
        failures.append("the model did not see the fixture window")
    run_state = result.get("run_state")
    if run_state is not None and FIXED_LINE.strip() in json.dumps(run_state):
        failures.append("persisted run state holds patch bytes")
    if failures:
        print("FAIL: " + "; ".join(failures))
        return 1
    print(f"PASS: connector-local loop validated with {len(MockModel.requests)} model call(s); "
          f"core actions {unique_actions}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
