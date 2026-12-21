"""The combined core's /health carries the contracts version Ignis checks at handshake."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

SCRIPT = """
import json, sys
sys.path[:0] = [%(dispatch)r, %(agent)r, %(repo)r]
import run
from starlette.testclient import TestClient
print(json.dumps(TestClient(run.create_app()).get("/health").json()))
"""


def test_combined_core_health_reports_contracts_version(tmp_path):
    script = SCRIPT % {"dispatch": str(REPO / "dispatch"), "agent": str(REPO / "agent"), "repo": str(REPO)}
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "RAPHAEL_MODEL_ENABLED": "0", "RAPHAEL_AGENT_DATA_DIR": str(tmp_path)},
    )
    assert result.returncode == 0, result.stderr
    body = json.loads(result.stdout.strip().splitlines()[-1])
    assert body["ok"] is True
    expected = (REPO / "CONTRACTS_VERSION").read_text(encoding="utf-8").strip()
    assert body["contracts_version"] == expected
